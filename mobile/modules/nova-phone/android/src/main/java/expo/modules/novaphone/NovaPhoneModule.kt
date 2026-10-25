package expo.modules.novaphone

import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.media.AudioAttributes
import android.media.AudioManager
import android.media.Ringtone
import android.media.RingtoneManager
import android.net.Uri
import android.os.BatteryManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.provider.Settings
import android.provider.Telephony
import android.telecom.TelecomManager
import android.telephony.SmsManager
import expo.modules.kotlin.modules.Module
import expo.modules.kotlin.modules.ModuleDefinition

class NovaPhoneModule : Module() {
  private val context: Context
    get() = appContext.reactContext ?: throw IllegalStateException("React context is not available")

  private var ringtone: Ringtone? = null
  private var previousAlarmVolume: Int? = null
  private val handler = Handler(Looper.getMainLooper())

  override fun definition() = ModuleDefinition {
    Name("NovaPhone")

    Events("onNotification", "onNova")

    OnCreate { instance = this@NovaPhoneModule }

    // the app's own listener has the mic while Nova is on screen; the background one takes over when it isn't
    // while Nova is on screen, voice requests show in the app; otherwise in the floating sphere
    OnActivityEntersForeground {
      NovaWakeService.appForeground = true
      if (voiceOn) NovaWakeService.start(context)
    }
    OnActivityEntersBackground {
      NovaWakeService.appForeground = false
      // "Hey Nova" with the app closed only if the owner turned it on
      if (!WakeSettings.isEnabled(context)) NovaWakeService.stop(context)
    }
    OnActivityDestroys { NovaWakeService.appForeground = false }
    OnDestroy {
      if (instance === this@NovaPhoneModule) instance = null
      stopRinging()
    }

    // ---------------------------------------------------- notification access

    Function("isNotificationAccessGranted") {
      val enabled = Settings.Secure.getString(context.contentResolver, "enabled_notification_listeners").orEmpty()
      val me = ComponentName(context, NovaNotificationListener::class.java).flattenToString()
      enabled.split(":").any { it == me }
    }

    Function("openNotificationAccessSettings") {
      val intent = Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
      context.startActivity(intent)
    }

    // ------------------------------------------------------------ keep alive

    Function("startKeepAlive") {
      val intent = Intent(context, NovaKeepAliveService::class.java)
      if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) context.startForegroundService(intent)
      else context.startService(intent)
      Unit
    }

    Function("stopKeepAlive") {
      context.stopService(Intent(context, NovaKeepAliveService::class.java))
      Unit
    }

    // ---------------------------------------------------------- Nova on the phone

    Function("setGeminiKey") { key: String ->
      WakeSettings.setGeminiKey(context, key)
    }

    Function("hasGeminiKey") {
      Gemini.access(context) != null  // true without a personal key when the build has Firebase AI Logic
    }

    Function("setGoogleAccount") { email: String, name: String ->
      WakeSettings.setGoogleAccount(context, email, name)
    }

    /** Start the voice engine (mic button + "Hey Nova" while the app is open). */
    Function("startVoice") {
      voiceOn = true
      NovaWakeService.appForeground = true
      NovaWakeService.clearTapToStart(context)
      NovaWakeService.start(context)
    }

    /** "Hey Nova" also when the app is closed or the screen is off. */
    Function("setAlwaysListening") { on: Boolean ->
      WakeSettings.setEnabled(context, on)
    }

    Function("isAlwaysListening") {
      WakeSettings.isEnabled(context)
    }

    Function("listenNow") {
      val service = NovaWakeService.instance
      if (service == null) {
        voiceOn = true
        NovaWakeService.start(context)
        false
      } else {
        service.requestListen()
        true
      }
    }

    Function("cancel") {
      NovaWakeService.instance?.cancel()
      Unit
    }

    AsyncFunction("ask") { text: String, imageBase64: String?, imageMime: String? ->
      NovaBrain.ask(context, text, imageBase64, imageMime, AppBridge)
    }

    // filesJson: [{uri, name, mime, size}] from the document picker (any file type)
    AsyncFunction("askFiles") { text: String, filesJson: String ->
      NovaBrain.ask(context, text, null, null, AppBridge, Attachments.load(context, filesJson))
    }

    Function("answerConfirm") { id: String, ok: Boolean ->
      AppBridge.answer(id, ok)
    }

    Function("setPersonality") { assistantName: String, persona: String ->
      WakeSettings.setPersonality(context, assistantName, persona)
      NovaBrain.reset()
    }

    Function("setUsePc") { on: Boolean ->
      PcRelay.setEnabled(context, on)
    }

    Function("pcBrainEnabled") {
      PcRelay.enabled(context)
    }

    AsyncFunction("pcOnline") {
      PcRelay.pcOnline(context)
    }

    Function("isPlayBuild") {
      AppCheck.isPlayBuild(context)
    }

    // Copy an answer (no expo-clipboard dependency needed for one call)
    Function("copyText") { text: String ->
      val clipboard = context.getSystemService(Context.CLIPBOARD_SERVICE) as android.content.ClipboardManager
      clipboard.setPrimaryClip(android.content.ClipData.newPlainText("Nova", text))
      true
    }

    // "Delete my account & data": everything Nova keeps on this phone
    Function("wipeData") {
      NovaBrain.reset()
      Memory.clear(context)
      ChatLog.clear(context)
      WakeSettings.clearPersonalKey(context)
    }

    Function("resetChat") {
      NovaBrain.reset()
    }

    Function("memories") {
      Memory.all(context)
    }

    Function("canDrawOverlays") {
      Settings.canDrawOverlays(context)
    }

    Function("openOverlaySettings") {
      val intent = Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:${context.packageName}"))
        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
      context.startActivity(intent)
    }

    Function("isIgnoringBatteryOptimizations") {
      context.getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(context.packageName)
    }

    Function("requestIgnoreBatteryOptimizations") {
      @Suppress("BatteryLife")
      val intent = Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:${context.packageName}"))
        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
      try {
        context.startActivity(intent)
      } catch (e: Exception) {
        // Play build (permission removed) or OEM without the dialog: open the list instead
        context.startActivity(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
      }
    }

    // ------------------------------------------------------------------ ring

    Function("ring") { seconds: Int ->
      handler.post { startRinging(seconds.coerceIn(5, 120)) }
      Unit
    }

    Function("stopRinging") {
      handler.post { stopRinging() }
      Unit
    }

    // ---------------------------------------------------------------- status

    Function("batteryStatus") {
      val intent = context.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
      val level = intent?.getIntExtra(BatteryManager.EXTRA_LEVEL, -1) ?: -1
      val scale = intent?.getIntExtra(BatteryManager.EXTRA_SCALE, 100) ?: 100
      val status = intent?.getIntExtra(BatteryManager.EXTRA_STATUS, -1) ?: -1
      mapOf(
        "percent" to if (level >= 0) level * 100 / scale else -1,
        "charging" to (status == BatteryManager.BATTERY_STATUS_CHARGING || status == BatteryManager.BATTERY_STATUS_FULL)
      )
    }

    // ------------------------------------------------------------------- SMS

    AsyncFunction("sendSms") { number: String, message: String ->
      val sms = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
        context.getSystemService(SmsManager::class.java)
      } else {
        @Suppress("DEPRECATION")
        SmsManager.getDefault()
      }
      val parts = sms.divideMessage(message)
      sms.sendMultipartTextMessage(number, null, parts, null, null)
      "Sent to $number"
    }

    AsyncFunction("readSms") { fromContains: String, limit: Int ->
      val out = mutableListOf<Map<String, Any>>()
      val projection = arrayOf(Telephony.Sms.ADDRESS, Telephony.Sms.BODY, Telephony.Sms.DATE)
      val selection = if (fromContains.isNotBlank()) "${Telephony.Sms.ADDRESS} LIKE ?" else null
      val args = if (fromContains.isNotBlank()) arrayOf("%$fromContains%") else null
      context.contentResolver.query(
        Telephony.Sms.Inbox.CONTENT_URI, projection, selection, args, "${Telephony.Sms.DATE} DESC"
      )?.use { c ->
        while (c.moveToNext() && out.size < limit.coerceIn(1, 50)) {
          out.add(mapOf("from" to c.getString(0).orEmpty(), "body" to c.getString(1).orEmpty(), "date" to c.getLong(2)))
        }
      }
      out
    }

    // ----------------------------------------------------------------- calls

    AsyncFunction("placeCall") { number: String ->
      // TelecomManager works from the background, unlike starting an ACTION_CALL activity
      val telecom = context.getSystemService(Context.TELECOM_SERVICE) as TelecomManager
      telecom.placeCall(Uri.fromParts("tel", number, null), null)
      "Calling $number"
    }
  }

  private fun startRinging(seconds: Int) {
    stopRinging()
    val audio = context.getSystemService(Context.AUDIO_SERVICE) as AudioManager
    previousAlarmVolume = audio.getStreamVolume(AudioManager.STREAM_ALARM)
    audio.setStreamVolume(AudioManager.STREAM_ALARM, audio.getStreamMaxVolume(AudioManager.STREAM_ALARM), 0)
    val uri = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM)
      ?: RingtoneManager.getDefaultUri(RingtoneManager.TYPE_RINGTONE)
    ringtone = RingtoneManager.getRingtone(context, uri)?.apply {
      audioAttributes = AudioAttributes.Builder()
        .setUsage(AudioAttributes.USAGE_ALARM)
        .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
        .build()
      if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) isLooping = true
      play()
    }
    handler.postDelayed({ stopRinging() }, seconds * 1000L)
  }

  private fun stopRinging() {
    handler.removeCallbacksAndMessages(null)
    ringtone?.stop()
    ringtone = null
    previousAlarmVolume?.let { vol ->
      val audio = appContext.reactContext?.getSystemService(Context.AUDIO_SERVICE) as? AudioManager
      audio?.setStreamVolume(AudioManager.STREAM_ALARM, vol, 0)
    }
    previousAlarmVolume = null
  }

  private var voiceOn = false

  companion object {
    /** Voice/brain progress for the app screen: listening, thinking, heard, tool, reply, confirm, idle. */
    fun emitNova(type: String, text: String, id: String) {
      instance?.sendEvent("onNova", mapOf("type" to type, "text" to text, "id" to id))
    }

    @Volatile
    var instance: NovaPhoneModule? = null

    fun emitNotification(app: String, packageName: String, title: String, text: String, postedAt: Long) {
      instance?.sendEvent(
        "onNotification",
        mapOf("app" to app, "package" to packageName, "title" to title, "text" to text, "postedAt" to postedAt)
      )
    }
  }
}
