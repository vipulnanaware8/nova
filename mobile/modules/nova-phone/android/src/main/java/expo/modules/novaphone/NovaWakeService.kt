package expo.modules.novaphone

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.MediaRecorder
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import android.os.VibrationEffect
import android.os.Vibrator
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.util.Log
import java.io.ByteArrayOutputStream
import java.util.Locale
import java.util.UUID
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import kotlin.math.log10
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sqrt

/**
 * Always-on "Hey Nova" for the phone, also when the app is closed or the screen is off.
 *
 * Listens with the on-device keyword model ([WakeWord]); nothing leaves the phone until it fires.
 * Then it shows the sphere, records the request, has Gemini transcribe it (double-checking it really
 * started with "Hey Nova"), answers with [NovaBrain] (phone tools), speaks the reply and listens again.
 * The same engine serves the app's mic button; while the app is on screen it shows the conversation there.
 */
class NovaWakeService : Service() {
  override fun onBind(intent: Intent?): IBinder? = null

  @Volatile private var stopping = false
  @Volatile private var cancelled = false
  private var thread: Thread? = null
  private var wakeLock: PowerManager.WakeLock? = null
  private var tts: TextToSpeech? = null
  @Volatile private var ttsReady = false
  @Volatile private var listenRequested = false

  override fun onCreate() {
    super.onCreate()
    instance = this
    tts = TextToSpeech(this) { status -> ttsReady = status == TextToSpeech.SUCCESS }
  }

  override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
    if (intent?.action == ACTION_TURN_OFF) {
      WakeSettings.setEnabled(this, false)
      stopSelf()
      return START_NOT_STICKY
    }
    try {
      goForeground()
    } catch (e: Exception) {
      // Android refuses microphone services started from the background (e.g. right after boot)
      Log.w(TAG, "can't listen in the background yet", e)
      showTapToStart(this)
      stopSelf()
      return START_NOT_STICKY
    }
    if (wakeLock == null) {
      // keep the CPU awake so listening continues with the screen off
      wakeLock = getSystemService(PowerManager::class.java)
        .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "nova:wake").apply { acquire() }
    }
    if (thread?.isAlive != true) {
      stopping = false
      thread = Thread({ listen() }, "nova-wake").apply { start() }
    }
    return START_STICKY
  }

  override fun onDestroy() {
    stopping = true
    cancelled = true
    thread?.join(1500)
    thread = null
    wakeLock?.let { if (it.isHeld) it.release() }
    wakeLock = null
    tts?.shutdown()
    tts = null
    if (instance === this) instance = null
    Sphere.hide()
    super.onDestroy()
  }

  // ------------------------------------------------------------ foreground

  private fun goForeground() {
    val nm = getSystemService(NotificationManager::class.java)
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
      // MIN importance: no icon in the status bar, the notification sits collapsed at the bottom of the shade
      nm.createNotificationChannel(NotificationChannel(CHANNEL, "Hey Nova listening", NotificationManager.IMPORTANCE_MIN))
    }
    val open = PendingIntent.getActivity(
      this, 0, packageManager.getLaunchIntentForPackage(packageName),
      PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
    )
    val off = PendingIntent.getService(
      this, 2, Intent(this, NovaWakeService::class.java).setAction(ACTION_TURN_OFF),
      PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
    )
    val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
      Notification.Builder(this, CHANNEL)
    } else {
      @Suppress("DEPRECATION")
      Notification.Builder(this)
    }
    val notification = builder
      .setContentTitle("Listening for “Hey Nova”")
      .setContentText("Say “Hey Nova” any time - nothing is sent until you do")
      .setSmallIcon(applicationInfo.icon)
      .setContentIntent(open)
      .addAction(Notification.Action.Builder(null, "Turn off", off).build())
      .setOngoing(true)
      .build()
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
      startForeground(NOTIFICATION_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE)
    } else {
      startForeground(NOTIFICATION_ID, notification)
    }
  }

  // ------------------------------------------------------------- listening

  private fun listen() {
    val wake = try {
      WakeWord(assets)
    } catch (e: Throwable) {
      Log.e(TAG, "wake word model failed to load", e)
      stopSelf()
      return
    }
    val chunk = ShortArray(CHUNK)
    val floats = FloatArray(CHUNK)
    val ring = ShortArray(PRE_ROLL)
    var ringPos = 0
    var ringFull = false
    var rec: AudioRecord? = null
    try {
      while (!stopping) {
        if (inCall()) {
          if (rec != null) Log.i(TAG, "paused during a call")
          rec?.release()
          rec = null
          Thread.sleep(500)
          continue
        }
        if (rec == null) {
          rec = openMic()
          Log.i(TAG, if (rec != null) "listening for Hey Nova" else "microphone unavailable, retrying")
          if (rec == null) {
            Thread.sleep(2000)
            continue
          }
          wake.reset()
          ringPos = 0
          ringFull = false
        }
        val n = rec.read(chunk, 0, CHUNK)
        if (n <= 0) {
          rec.release()
          rec = null
          Thread.sleep(500)
          continue
        }
        for (i in 0 until n) {
          ring[ringPos] = chunk[i]
          ringPos = (ringPos + 1) % PRE_ROLL
          if (ringPos == 0) ringFull = true
            floats[i] = chunk[i] / 32768f
        }
        val heard = wake.feed(if (n == CHUNK) floats else floats.copyOf(n))
        val button = listenRequested
        if (heard || button) {
          listenRequested = false
          Log.i(TAG, if (heard) "wake word heard" else "mic button")
          val pre = if (!heard) null
          else if (ringFull) ring.copyOfRange(ringPos, PRE_ROLL) + ring.copyOfRange(0, ringPos)
          else ring.copyOf(ringPos)
          try {
            handleRequest(rec, pre)
          } catch (e: Exception) {
            Log.e(TAG, "request failed", e)
            Sphere.hide()
            AppBridge.emit("idle")
          }
          // drop what the mic heard meanwhile (Nova's own voice) and start fresh
          rec.stop()
          rec.startRecording()
          wake.reset()
          ringPos = 0
          ringFull = false
        }
      }
    } catch (e: InterruptedException) {
      // stopping
    } finally {
      rec?.release()
      wake.release()
    }
  }

  private fun openMic(): AudioRecord? {
    if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) return null
    val min = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
    return try {
      val rec = AudioRecord(
        MediaRecorder.AudioSource.VOICE_RECOGNITION, RATE, AudioFormat.CHANNEL_IN_MONO,
        AudioFormat.ENCODING_PCM_16BIT, max(min, RATE * 2),
      )
      if (rec.state != AudioRecord.STATE_INITIALIZED) {
        rec.release()
        null
      } else {
        rec.startRecording()
        rec
      }
    } catch (e: Exception) {
      null
    }
  }

  private fun inCall(): Boolean {
    val mode = getSystemService(AudioManager::class.java).mode
    return mode == AudioManager.MODE_IN_CALL || mode == AudioManager.MODE_IN_COMMUNICATION
  }

  // --------------------------------------------------------------- request

  /** pre = audio from before the wake word (null when the mic button was pressed). */
  private fun handleRequest(rec: AudioRecord, pre: ShortArray?) {
    cancelled = false
    val ui = VoiceUi(this, appForeground)
    current = ui
    vibrate()
    Sphere.onCancel = { cancel() }
    val key = Gemini.access(this)
    if (key == null) {
      finish(ui, "Please add your Gemini API key in Nova first.", 2500)
      return
    }
    val noise = if (pre != null) noiseOf(pre) else 300.0
    var text: String
    if (pre != null) {
      // kept talking after "Hey Nova"? then transcribe the whole sentence and check the wake phrase
      val after = capture(rec, 1200, noise)
      if (cancelled) return
      if (after == null) {
        text = askYes(rec, ui, key, noise) ?: return
      } else {
        ui.thinking()
        val heard = Gemini.transcribe(key, wav(pre + after))
        val rest = WakePhrase.split(heard)
        if (rest == null) {
          Log.i(TAG, "not for Nova: $heard")
          ui.hide()  // the spotter fired on something else: disappear quietly
          return
        }
        text = if (rest.isBlank()) askYes(rec, ui, key, noise) ?: return else rest
      }
    } else {
      val audio = capture(rec, 6000, noise)
      if (audio == null || cancelled) {
        ui.hide()
        return
      }
      ui.thinking()
      text = Gemini.transcribe(key, wav(audio))
    }
    if (cancelled) return
    if (text.isBlank()) {
      ui.hide()
      return
    }
    ui.heard(text)
    val reply = NovaBrain.ask(this, text, null, null, ui)
    if (cancelled) return
    finish(ui, reply, 1500)
  }

  /** "Hey Nova" on its own: say "Yes?" and listen for the request. */
  private fun askYes(rec: AudioRecord, ui: VoiceUi, key: Gemini.Access, noise: Double): String? {
    ui.reply("Yes?")
    rec.stop()
    speak("Yes?")
    rec.startRecording()
    ui.listening()
    val audio = capture(rec, 6000, noise)
    if (audio == null || cancelled) {
      ui.hide()
      return null
    }
    ui.thinking()
    return Gemini.transcribe(key, wav(audio)).also { if (it.isBlank()) ui.hide() }.ifBlank { null }
  }

  private fun finish(ui: VoiceUi, text: String, lingerMs: Long) {
    ui.reply(text)
    speak(text)
    ui.hide(lingerMs)
    current = null
  }

  @Volatile private var current: VoiceUi? = null

  /** Stop the request in progress (sphere tapped, or the stop button in the app). */
  fun cancel() {
    cancelled = true
    tts?.stop()
    current?.hide()
    current = null
  }

  /** Mic button in the app: listen for one request now. */
  fun requestListen() {
    listenRequested = true
  }

  /** Records until the speaker stops (0.8 s quiet). Null if nobody spoke within [waitMs]. */
  private fun capture(rec: AudioRecord, waitMs: Int, noise: Double): ShortArray? {
    val buf = ShortArray(RATE * MAX_SECONDS)
    val chunk = ShortArray(CHUNK)
    val threshold = max(noise * 3.0, 400.0)
    var len = 0
    var elapsed = 0
    var silence = 0
    var speech = 0
    var started = false
    while (!cancelled && !stopping && elapsed < MAX_SECONDS * 1000) {
      val n = rec.read(chunk, 0, CHUNK)
      if (n <= 0) break
      elapsed += n * 1000 / RATE
      val level = rms(chunk, n)
      Sphere.level = ((20 * log10(max(level, 1.0) / 32768.0) + 55) / 45).toFloat().coerceIn(0f, 1f)
      if (appForeground) AppBridge.emit("level", "%.2f".format(java.util.Locale.US, Sphere.level))  // orb in the app
      val take = min(n, buf.size - len)
      System.arraycopy(chunk, 0, buf, len, take)
      len += take
      if (level > threshold) {
        started = true
        silence = 0
        speech += n * 1000 / RATE
      } else {
        silence += n * 1000 / RATE
      }
      if (!started && elapsed >= waitMs) break
      if (started && silence >= END_SILENCE_MS) break
    }
    Sphere.level = 0f
    return if (started && speech >= 300) buf.copyOf(len) else null
  }

  private fun noiseOf(pcm: ShortArray): Double {
    var quietest = Double.MAX_VALUE
    var i = 0
    while (i + CHUNK <= pcm.size) {
      quietest = min(quietest, rms(pcm.copyOfRange(i, i + CHUNK), CHUNK))
      i += CHUNK
    }
    return if (quietest == Double.MAX_VALUE) 200.0 else quietest
  }

  private fun rms(pcm: ShortArray, n: Int): Double {
    var sum = 0.0
    for (i in 0 until n) sum += pcm[i].toDouble() * pcm[i]
    return if (n == 0) 0.0 else sqrt(sum / n)
  }

  private fun wav(pcm: ShortArray): ByteArray {
    val data = pcm.size * 2
    val out = ByteArrayOutputStream(44 + data)
    fun i32(v: Int) = out.write(byteArrayOf(v.toByte(), (v shr 8).toByte(), (v shr 16).toByte(), (v shr 24).toByte()))
    fun i16(v: Int) = out.write(byteArrayOf(v.toByte(), (v shr 8).toByte()))
    out.write("RIFF".toByteArray()); i32(36 + data); out.write("WAVE".toByteArray())
    out.write("fmt ".toByteArray()); i32(16); i16(1); i16(1); i32(RATE); i32(RATE * 2); i16(2); i16(16)
    out.write("data".toByteArray()); i32(data)
    val bytes = ByteArray(data)
    for (i in pcm.indices) {
      bytes[2 * i] = pcm[i].toInt().toByte()
      bytes[2 * i + 1] = (pcm[i].toInt() shr 8).toByte()
    }
    out.write(bytes)
    return out.toByteArray()
  }

  // ---------------------------------------------------------------- output

  private fun speak(text: String) {
    val engine = tts ?: return
    if (!ttsReady || text.isBlank() || cancelled) return
    val clean = text.replace(Regex("[*_`#>]+"), "").replace(Regex("\\s+"), " ").trim()
    engine.language = if (DEVANAGARI.containsMatchIn(clean)) Locale("hi", "IN") else Locale("en", "IN")
    val done = CountDownLatch(1)
    engine.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
      override fun onStart(utteranceId: String?) {}
      override fun onDone(utteranceId: String?) = done.countDown()
      @Deprecated("old API")
      override fun onError(utteranceId: String?) = done.countDown()
      override fun onStop(utteranceId: String?, interrupted: Boolean) = done.countDown()
    })
    engine.speak(clean, TextToSpeech.QUEUE_FLUSH, null, UUID.randomUUID().toString())
    done.await(min(90L, 4L + clean.length / 10), TimeUnit.SECONDS)
  }

  private fun vibrate() {
    try {
      val v = getSystemService(Vibrator::class.java) ?: return
      if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
        v.vibrate(VibrationEffect.createOneShot(40, VibrationEffect.DEFAULT_AMPLITUDE))
      } else {
        @Suppress("DEPRECATION")
        v.vibrate(40)
      }
    } catch (e: Exception) {
      // no vibrator
    }
  }

  companion object {
    private const val TAG = "NovaWake"
    private const val CHANNEL = "nova_listening_quiet"  // new id: channel importance can't change after creation
    private const val TAP_CHANNEL = "nova_wake"
    private const val NOTIFICATION_ID = 4712
    private const val TAP_NOTIFICATION_ID = 4714
    private const val ACTION_TURN_OFF = "expo.modules.novaphone.WAKE_OFF"
    private const val RATE = WakeWord.SAMPLE_RATE
    private const val CHUNK = 1600            // 100 ms
    private const val PRE_ROLL = RATE * 2     // keep 2 s so the clip includes "Hey Nova"
    private const val MAX_SECONDS = 10
    private const val END_SILENCE_MS = 800
    private val DEVANAGARI = Regex("[\\u0900-\\u097F]")

    @Volatile var instance: NovaWakeService? = null
      private set

    /** True while the Nova app is on screen: its own listener has the mic. */
    @Volatile var appForeground = false

    fun start(context: Context) {
      val intent = Intent(context, NovaWakeService::class.java)
      try {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) context.startForegroundService(intent)
        else context.startService(intent)
      } catch (e: Exception) {
        Log.w(TAG, "start refused", e)
        showTapToStart(context)
      }
    }

    fun stop(context: Context) {
      context.stopService(Intent(context, NovaWakeService::class.java))
    }

    /** Android blocked background listening (usually right after a restart): ask for one tap. */
    fun showTapToStart(context: Context) {
      val nm = context.getSystemService(NotificationManager::class.java)
      if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
        nm.createNotificationChannel(NotificationChannel(TAP_CHANNEL, "Hey Nova needs a tap", NotificationManager.IMPORTANCE_DEFAULT))
      }
      val open = PendingIntent.getActivity(
        context, 3, context.packageManager.getLaunchIntentForPackage(context.packageName),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
      )
      val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
        Notification.Builder(context, TAP_CHANNEL)
      } else {
        @Suppress("DEPRECATION")
        Notification.Builder(context)
      }
      nm.notify(TAP_NOTIFICATION_ID, builder
        .setContentTitle("Tap to turn on “Hey Nova”")
        .setContentText("Android needs you to open Nova once after a restart")
        .setSmallIcon(context.applicationInfo.icon)
        .setContentIntent(open)
        .setAutoCancel(true)
        .build())
    }

    fun clearTapToStart(context: Context) {
      context.getSystemService(NotificationManager::class.java).cancel(TAP_NOTIFICATION_ID)
    }
  }
}
