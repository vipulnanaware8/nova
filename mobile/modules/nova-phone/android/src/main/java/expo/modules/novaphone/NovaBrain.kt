package expo.modules.novaphone

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Build
import android.util.Log
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import org.json.JSONArray
import org.json.JSONObject

/** Nova's brain on the phone: Gemini + phone tools, no PC needed. */
object NovaBrain {
  interface Ui {
    /** Short progress line ("Calling Mom…"). */
    fun status(text: String)
    /** A piece of the answer, as the model writes it (streaming). */
    fun chunk(text: String) {}
    /** Ask the user to allow a risky action; blocks until answered. */
    fun confirm(question: String): Boolean
  }

  private const val TAG = "NovaBrain"
  private const val MAX_STEPS = 8
  private const val FORGET_AFTER_MS = 15 * 60_000L
  private val history = ArrayList<JSONObject>()
  private var lastTurn = 0L

  @Synchronized
  fun reset() {
    history.clear()
  }

  /** One user turn (text, optionally with a photo). Returns Nova's reply. Call off the main thread. */
  @Synchronized
  fun ask(ctx: Context, text: String, imageBase64: String? = null, imageMime: String? = null, ui: Ui,
          files: List<Attachments.Att> = emptyList()): String {
    // One brain: plain questions go to Nova on the owner's PC when it's online (same memory, skills, PC control)
    if (imageBase64.isNullOrEmpty() && files.isEmpty() && text.isNotBlank()) {
      PcRelay.ask(ctx, text, ui)?.let { reply ->
        ChatLog.add(ctx, "user", text)
        ChatLog.add(ctx, "nova", reply)
        return reply
      }
    }
    val key = Gemini.access(ctx) ?: return "Please add your Gemini API key in Nova's settings first."
    if (System.currentTimeMillis() - lastTurn > FORGET_AFTER_MS) history.clear()
    val parts = JSONArray()
    if (!imageBase64.isNullOrEmpty()) {
      parts.put(JSONObject().put("inlineData", JSONObject().put("mimeType", imageMime ?: "image/jpeg").put("data", imageBase64)))
    }
    val fileParts = Attachments.parts(files)
    for (i in 0 until fileParts.length()) parts.put(fileParts.get(i))
    parts.put(JSONObject().put("text", text.ifBlank { if (files.isEmpty()) "What is this?" else "Please look at the attached file(s)." }))
    history.add(JSONObject().put("role", "user").put("parts", parts))
    trim()

    var searches = 0  // the lite model otherwise re-searches many times for one question
    try {
      for (step in 0 until MAX_STEPS) {
        val body = JSONObject()
          .put("systemInstruction", JSONObject().put("parts", JSONArray().put(JSONObject().put("text", systemPrompt(ctx)))))
          .put("contents", JSONArray(history))
          .put("tools", JSONArray().put(JSONObject().put("functionDeclarations", PhoneTools.declarations(ctx))))
          .put("generationConfig", JSONObject().put("temperature", 0.7))
        val response = Gemini.generateStreaming(key, body) { piece -> ui.chunk(piece) }
        val content = response.optJSONArray("candidates")?.optJSONObject(0)?.optJSONObject("content")
          ?: return "Sorry, I didn't get an answer. Please try again."
        if (!content.has("role")) content.put("role", "model")
        history.add(content)

        val modelParts = content.optJSONArray("parts") ?: JSONArray()
        val calls = (0 until modelParts.length()).mapNotNull { modelParts.optJSONObject(it)?.optJSONObject("functionCall") }
        if (calls.isEmpty()) {
          lastTurn = System.currentTimeMillis()
          val reply = Gemini.textOf(response).ifBlank { "Done." }
          ChatLog.add(ctx, "user", text)
          ChatLog.add(ctx, "nova", reply)
          return reply
        }
        val results = JSONArray()
        for (call in calls) {
          val name = call.optString("name")
          val args = call.optJSONObject("args") ?: JSONObject()
          ui.status(PhoneTools.describe(name, args))
          if (name == "web_search") searches++
          val result = if (name == "web_search" && searches > 3) {
            "Search limit reached: answer now from the results you already have."
          } else try {
            PhoneTools.run(ctx, name, args, ui)
          } catch (e: Exception) {
            Log.w(TAG, "tool $name failed", e)
            "Error: ${e.message}"
          }
          results.put(JSONObject().put("functionResponse", JSONObject().put("name", name).put("response", JSONObject().put("result", result))))
        }
        history.add(JSONObject().put("role", "user").put("parts", results))
      }
      return "That took too many steps. Please try again."
    } catch (e: GeminiException) {
      history.clear()
      return when (e.status) {
        400, 401, 403 -> "Gemini rejected the request (${e.message}). Check your Gemini key in settings."
        429 -> "Gemini's free limit is used up for now. Please try again in a minute."
        else -> "Gemini is busy right now. Please try again."
      }
    } catch (e: java.io.IOException) {
      history.clear()
      return "I can't reach the internet right now."
    }
  }

  /** Keep the last ~24 entries, always starting at a plain user message. */
  private fun trim() {
    while (history.size > 24) history.removeAt(0)
    while (history.isNotEmpty()) {
      val first = history[0]
      val firstPart = first.optJSONArray("parts")?.optJSONObject(0)
      if (first.optString("role") == "user" && firstPart?.has("functionResponse") != true) break
      history.removeAt(0)
    }
  }

  private fun systemPrompt(ctx: Context): String {
    val now = SimpleDateFormat("EEEE d MMMM yyyy, HH:mm (zzz)", Locale.ENGLISH).format(Date())
    val name = WakeSettings.userName(ctx)
    val memories = Memory.all(ctx)
    return buildString {
      append("You are ${WakeSettings.assistantName(ctx)}, a quick voice assistant living on the user's Android phone. ")
      append(when (WakeSettings.persona(ctx)) {
        "formal" -> "Personality: polite, professional and precise; no slang or jokes. "
        "funny" -> "Personality: playful and witty with light humour, still helpful and brief. "
        "crisp" -> "Personality: extremely brief, as few words as possible, no small talk. "
        else -> "Personality: warm, upbeat and casual, like a helpful friend. "
      })
      append("Now: $now. ")
      if (name.isNotBlank()) append("The user's name is $name. ")
      append("Replies are spoken aloud: keep them short (1-3 sentences), friendly, no markdown, no lists unless asked. ")
      append("Reply in the user's language: English, Hindi or Hinglish (Roman script), or Marathi. ")
      append("Use the tools to act on the phone (calls, SMS, WhatsApp, alarms, timers, reminders, apps, flashlight, volume, maps, music, Gmail, Calendar). ")
      append("The app asks the user to confirm risky actions itself, so just call the tool. ")
      append("You have live tools: get_weather for weather, get_news for news, web_search for anything else current or factual (scores, prices, people, events). Use them and then ANSWER with the facts; never say you lack real-time access. ")
      append("When the user shares a lasting fact or preference, save it with remember, even if they don't say 'remember'. For questions about earlier conversations use search_past_chats. ")
      append("If the user shares a photo or attaches files (PDF, documents, spreadsheets, audio, video, code), read them carefully and answer about them; for long documents you may use a few more sentences. ")
      append("Always answer in words. Only call generate_image when the user explicitly asks you to draw, make or create a picture, logo or wallpaper; never answer a question with a picture. ")
      append("If something needs Google sign-in or a permission that's missing, say so simply. ")
      if (memories.isNotEmpty()) append("Things the user asked you to remember: ${memories.joinToString("; ")}. ")
    }
  }
}

/** Facts the user asked Nova to remember (on this phone only). */
object Memory {
  private fun prefs(ctx: Context) = ctx.getSharedPreferences("nova_memory", Context.MODE_PRIVATE)

  fun all(ctx: Context): List<String> = JSONArray(prefs(ctx).getString("facts", "[]")).let { a ->
    (0 until a.length()).map { a.getString(it) }
  }

  fun add(ctx: Context, fact: String) {
    val list = all(ctx).toMutableList()
    if (fact.isNotBlank() && fact !in list) list.add(fact.trim())
    prefs(ctx).edit().putString("facts", JSONArray(list.takeLast(50)).toString()).apply()
  }

  fun clear(ctx: Context) {
    prefs(ctx).edit().clear().apply()
  }

  fun forget(ctx: Context, text: String): Int {
    val list = all(ctx)
    val keep = list.filterNot { it.contains(text, ignoreCase = true) }
    prefs(ctx).edit().putString("facts", JSONArray(keep).toString()).apply()
    return list.size - keep.size
  }
}

/** Posts the reminder notification at the chosen time. */
class NovaReminderReceiver : BroadcastReceiver() {
  override fun onReceive(context: Context, intent: Intent) {
    val text = intent.getStringExtra("text") ?: return
    val nm = context.getSystemService(NotificationManager::class.java)
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
      nm.createNotificationChannel(NotificationChannel("nova_reminders", "Reminders", NotificationManager.IMPORTANCE_HIGH))
    }
    val open = PendingIntent.getActivity(context, 0, context.packageManager.getLaunchIntentForPackage(context.packageName),
      PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
    val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
      Notification.Builder(context, "nova_reminders")
    } else {
      @Suppress("DEPRECATION")
      Notification.Builder(context)
    }
    nm.notify(text.hashCode(), builder
      .setSmallIcon(context.applicationInfo.icon)
      .setContentTitle("Reminder")
      .setContentText(text)
      .setContentIntent(open)
      .setAutoCancel(true)
      .build())
  }
}

/** "Hey Nova" check on the transcript (the on-device spotter sometimes fires on similar words). */
object WakePhrase {
  private val GREETINGS = setOf("hey", "hi", "hay", "he", "hai", "ok", "okay", "a", "ay", "हे", "है", "हाय")
  private val NAMES = listOf("nova", "noah", "nava", "novaa", "nowa", "nover", "novah", "noba", "नोवा", "नोवाह")

  private fun isName(w: String) = w in NAMES || NAMES.any { similarity(w, it) >= 0.75 }

  /** What follows "Hey Nova" ("" if nothing), or null if the transcript isn't for Nova. */
  fun split(text: String, maxLead: Int = 3): String? {
    val words = Regex("[\\p{L}\\p{M}\\p{N}']+").findAll(text).toList()
    fun rest(after: MatchResult) = text.substring(after.range.last + 1).trimStart(' ', ',', '.', '!', '?', '-', '।').trim()
    for (i in 0..minOf(maxLead, words.size - 2)) {
      if (words[i].value.lowercase() in GREETINGS && isName(words[i + 1].value.lowercase())) return rest(words[i + 1])
    }
    // the spotter heard "Hey Nova" but the transcript dropped the "hey"
    for (i in 0..minOf(maxLead, words.size - 1)) if (isName(words[i].value.lowercase())) return rest(words[i])
    return null
  }

  private fun similarity(a: String, b: String): Double {
    if (a.isEmpty() || b.isEmpty()) return 0.0
    val d = Array(a.length + 1) { IntArray(b.length + 1) }
    for (i in 0..a.length) d[i][0] = i
    for (j in 0..b.length) d[0][j] = j
    for (i in 1..a.length) for (j in 1..b.length) {
      d[i][j] = minOf(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + if (a[i - 1] == b[j - 1]) 0 else 1)
    }
    return 1.0 - d[a.length][b.length].toDouble() / maxOf(a.length, b.length)
  }
}

/** Talks to the Nova app's screen (events) while it's open. */
object AppBridge : NovaBrain.Ui {
  private val pending = ConcurrentHashMap<String, Pair<CountDownLatch, BooleanArray>>()

  fun emit(type: String, text: String = "", id: String = "") {
    NovaPhoneModule.emitNova(type, text, id)
  }

  override fun status(text: String) = emit("tool", text)

  override fun confirm(question: String): Boolean {
    val id = UUID.randomUUID().toString()
    val box = CountDownLatch(1) to BooleanArray(1)
    pending[id] = box
    emit("confirm", question, id)
    box.first.await(90, TimeUnit.SECONDS)
    pending.remove(id)
    return box.second[0]
  }

  fun answer(id: String, ok: Boolean) {
    pending[id]?.let {
      it.second[0] = ok
      it.first.countDown()
    }
  }
}

/** One spoken request's screen: the in-app view while Nova is open, otherwise the floating sphere. */
class VoiceUi(private val ctx: Context, private val inApp: Boolean) : NovaBrain.Ui {
  init {
    if (inApp) AppBridge.emit("listening") else Sphere.show(ctx)
  }

  fun listening(caption: String = "Listening…") {
    if (inApp) AppBridge.emit("listening", caption) else Sphere.update(OrbView.Mode.LISTENING, caption)
  }

  fun thinking(caption: String = "…") {
    if (inApp) AppBridge.emit("thinking", caption) else Sphere.update(OrbView.Mode.THINKING, caption)
  }

  fun heard(text: String) {
    if (inApp) AppBridge.emit("heard", text) else Sphere.update(OrbView.Mode.THINKING, "“$text”")
  }

  override fun chunk(text: String) {
    if (inApp) AppBridge.emit("chunk", text)  // the sphere shows the whole answer at the end instead
  }

  fun reply(text: String) {
    if (inApp) AppBridge.emit("reply", text) else Sphere.update(OrbView.Mode.SPEAKING, text)
  }

  override fun status(text: String) {
    if (inApp) AppBridge.emit("tool", text) else Sphere.update(OrbView.Mode.THINKING, text)
  }

  override fun confirm(question: String): Boolean {
    if (inApp) return AppBridge.confirm(question)
    val done = CountDownLatch(1)
    val answer = BooleanArray(1)
    Sphere.ask(question) { ok ->
      answer[0] = ok
      done.countDown()
    }
    done.await(90, TimeUnit.SECONDS)
    return answer[0]
  }

  fun hide(delayMs: Long = 0) {
    if (inApp) AppBridge.emit("idle") else Sphere.hide(delayMs)
  }
}

