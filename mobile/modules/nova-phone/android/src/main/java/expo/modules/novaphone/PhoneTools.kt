package expo.modules.novaphone

import android.Manifest
import android.accounts.Account
import android.app.AlarmManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraManager
import android.media.AudioManager
import android.net.Uri
import android.os.BatteryManager
import android.os.Build
import android.provider.AlarmClock
import android.provider.ContactsContract
import android.telecom.TelecomManager
import android.telephony.SmsManager
import android.util.Base64
import com.google.android.gms.auth.GoogleAuthUtil
import com.google.android.gms.auth.UserRecoverableAuthException
import java.net.URLEncoder
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone
import java.util.concurrent.TimeUnit
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject

/** Everything Nova can do on the phone by herself (Gemini function calling). */
object PhoneTools {
  const val GOOGLE_SCOPES = "https://www.googleapis.com/auth/gmail.modify https://www.googleapis.com/auth/calendar"
  // Play build: Gmail is a "restricted" scope (paid CASA security review), so only Calendar is asked for
  private const val PLAY_SCOPES = "https://www.googleapis.com/auth/calendar"
  private val PLAY_HIDDEN = setOf("call", "send_sms", "gmail_search", "gmail_read", "gmail_send")

  fun scopes(ctx: Context) = if (AppCheck.isPlayBuild(ctx)) PLAY_SCOPES else GOOGLE_SCOPES

  /** The tools this build offers (the Play build has no SMS/calls - Play allows those only for default apps). */
  fun declarations(ctx: Context): JSONArray {
    val all = declarations()
    if (!AppCheck.isPlayBuild(ctx)) return all
    val out = JSONArray()
    for (i in 0 until all.length()) if (all.getJSONObject(i).optString("name") !in PLAY_HIDDEN) out.put(all.getJSONObject(i))
    return out
  }

  private val http = OkHttpClient.Builder().connectTimeout(15, TimeUnit.SECONDS).readTimeout(30, TimeUnit.SECONDS).build()

  // ------------------------------------------------------------ declarations

  private fun fn(name: String, description: String, params: List<Triple<String, String, String>>, required: List<String> = emptyList()): JSONObject {
    val props = JSONObject()
    for ((p, type, desc) in params) props.put(p, JSONObject().put("type", type).put("description", desc))
    val schema = JSONObject().put("type", "object").put("properties", props)
    if (required.isNotEmpty()) schema.put("required", JSONArray(required))
    return JSONObject().put("name", name).put("description", description).put("parameters", schema)
  }

  fun declarations(): JSONArray = JSONArray()
    .put(fn("call", "Phone call a contact name or number.", listOf(Triple("who", "string", "contact name or phone number")), listOf("who")))
    .put(fn("send_sms", "Send an SMS text message.", listOf(Triple("who", "string", "contact name or number"), Triple("message", "string", "text to send")), listOf("who", "message")))
    .put(fn("send_whatsapp", "Open WhatsApp with a message ready to send to a contact.", listOf(Triple("who", "string", "contact name or number"), Triple("message", "string", "text")), listOf("who", "message")))
    .put(fn("find_contact", "Look up phone numbers in the phone's contacts.", listOf(Triple("name", "string", "name or part of it")), listOf("name")))
    .put(fn("set_alarm", "Set an alarm in the clock app.", listOf(Triple("hour", "integer", "0-23"), Triple("minute", "integer", "0-59"), Triple("label", "string", "optional label")), listOf("hour", "minute")))
    .put(fn("set_timer", "Start a countdown timer.", listOf(Triple("seconds", "integer", "length in seconds"), Triple("label", "string", "optional label")), listOf("seconds")))
    .put(fn("add_reminder", "Remind the user later with a notification.", listOf(Triple("text", "string", "what to remind"), Triple("when", "string", "local date-time yyyy-MM-ddTHH:mm")), listOf("text", "when")))
    .put(fn("open_app", "Open an app on the phone by its name.", listOf(Triple("name", "string", "app name, e.g. Instagram, Camera, Settings")), listOf("name")))
    .put(fn("flashlight", "Turn the flashlight (torch) on or off.", listOf(Triple("on", "boolean", "true = on")), listOf("on")))
    .put(fn("set_volume", "Set the media volume.", listOf(Triple("percent", "integer", "0-100")), listOf("percent")))
    .put(fn("navigate", "Start Google Maps directions to a place.", listOf(Triple("destination", "string", "place or address")), listOf("destination")))
    .put(fn("play_media", "Play a song, video or artist on YouTube.", listOf(Triple("query", "string", "what to play")), listOf("query")))
    .put(fn("open_website", "Open a website in the browser.", listOf(Triple("url", "string", "address")), listOf("url")))
    .put(fn("web_search", "Search the internet (Bing + Wikipedia) for anything current or factual: scores and results, prices, people, events, opening hours. One search is usually enough.", listOf(Triple("query", "string", "search words")), listOf("query")))
    .put(fn("get_weather", "Current weather and the next days' forecast for a city (default Pune).", listOf(Triple("place", "string", "city or place")), emptyList()))
    .put(fn("get_news", "Today's real news headlines from Google News India, optionally on a topic.", listOf(Triple("topic", "string", "topic, or empty for top stories"), Triple("hindi", "boolean", "Hindi headlines")), emptyList()))
    .put(fn("search_past_chats", "Search the user's earlier conversations with you (e.g. 'what did I ask yesterday?').", listOf(Triple("query", "string", "keywords")), listOf("query")))
    .put(fn("generate_image", "Create a picture from a description (drawings, photos, logos, wallpapers). Use a detailed English prompt: subject, style, colours, lighting. The picture is shown in the chat and saved to the gallery.",
      listOf(Triple("prompt", "string", "detailed English description"), Triple("shape", "string", "square (default), portrait (phone wallpaper) or landscape")), listOf("prompt")))
    .put(fn("battery", "Phone battery level and charging state.", emptyList()))
    .put(fn("remember", "Save a fact about the user for later conversations.", listOf(Triple("fact", "string", "the fact")), listOf("fact")))
    .put(fn("forget", "Forget saved facts containing some text.", listOf(Triple("text", "string", "text to match")), listOf("text")))
    .put(fn("gmail_search", "Find emails in Gmail (Gmail search syntax, e.g. is:unread, from:amazon).", listOf(Triple("query", "string", "Gmail query"), Triple("max", "integer", "max results, default 5")), listOf("query")))
    .put(fn("gmail_read", "Read one email by id (from gmail_search).", listOf(Triple("id", "string", "message id")), listOf("id")))
    .put(fn("gmail_send", "Send an email from the user's Gmail.", listOf(Triple("to", "string", "email address"), Triple("subject", "string", "subject"), Triple("body", "string", "text")), listOf("to", "subject", "body")))
    .put(fn("calendar_events", "List Google Calendar events from today on.", listOf(Triple("days", "integer", "how many days ahead, default 1")), emptyList()))
    .put(fn("calendar_add", "Add a Google Calendar event.", listOf(Triple("title", "string", "title"), Triple("start", "string", "local yyyy-MM-ddTHH:mm"), Triple("end", "string", "local yyyy-MM-ddTHH:mm")), listOf("title", "start", "end")))

  /** Short status line while a tool runs ("Calling Mom…"). */
  fun describe(name: String, args: JSONObject): String = when (name) {
    "call" -> "Calling ${args.optString("who")}…"
    "send_sms" -> "Texting ${args.optString("who")}…"
    "send_whatsapp" -> "Opening WhatsApp…"
    "web_search" -> "Searching the web…"
    "get_weather" -> "Checking the weather…"
    "get_news" -> "Getting today's headlines…"
    "search_past_chats" -> "Searching past chats…"
    "generate_image" -> "Painting your picture…"
    "gmail_search", "gmail_read" -> "Checking your Gmail…"
    "gmail_send" -> "Sending email…"
    "calendar_events", "calendar_add" -> "Checking your calendar…"
    "open_app" -> "Opening ${args.optString("name")}…"
    "navigate" -> "Getting directions…"
    "play_media" -> "Playing ${args.optString("query")}…"
    else -> "Working on it…"
  }

  // -------------------------------------------------------------------- run

  fun run(ctx: Context, name: String, a: JSONObject, ui: NovaBrain.Ui): String = when (name) {
    "call" -> call(ctx, a.optString("who"), ui)
    "send_sms" -> sms(ctx, a.optString("who"), a.optString("message"), ui)
    "send_whatsapp" -> whatsapp(ctx, a.optString("who"), a.optString("message"))
    "find_contact" -> findContacts(ctx, a.optString("name")).joinToString("\n") { "${it.first}: ${it.second}" }
      .ifBlank { if (hasPermission(ctx, Manifest.permission.READ_CONTACTS)) "No contact found." else "Contacts permission is off. Allow it in Nova's settings." }
    "set_alarm" -> start(ctx, Intent(AlarmClock.ACTION_SET_ALARM)
      .putExtra(AlarmClock.EXTRA_HOUR, a.optInt("hour")).putExtra(AlarmClock.EXTRA_MINUTES, a.optInt("minute"))
      .putExtra(AlarmClock.EXTRA_MESSAGE, a.optString("label", "Nova")).putExtra(AlarmClock.EXTRA_SKIP_UI, true),
      "Alarm set for %02d:%02d.".format(a.optInt("hour"), a.optInt("minute")))
    "set_timer" -> start(ctx, Intent(AlarmClock.ACTION_SET_TIMER)
      .putExtra(AlarmClock.EXTRA_LENGTH, a.optInt("seconds")).putExtra(AlarmClock.EXTRA_MESSAGE, a.optString("label", "Nova"))
      .putExtra(AlarmClock.EXTRA_SKIP_UI, true), "Timer started.")
    "add_reminder" -> reminder(ctx, a.optString("text"), a.optString("when"))
    "open_app" -> openApp(ctx, a.optString("name"))
    "flashlight" -> torch(ctx, a.optBoolean("on"))
    "set_volume" -> volume(ctx, a.optInt("percent"))
    "navigate" -> start(ctx, Intent(Intent.ACTION_VIEW, Uri.parse("google.navigation:q=" + Uri.encode(a.optString("destination")))),
      "Directions started.", Intent(Intent.ACTION_VIEW, Uri.parse("geo:0,0?q=" + Uri.encode(a.optString("destination")))))
    "play_media" -> start(ctx, Intent(Intent.ACTION_SEARCH).setPackage("com.google.android.youtube").putExtra("query", a.optString("query")),
      "Opened YouTube.", Intent(Intent.ACTION_VIEW, Uri.parse("https://www.youtube.com/results?search_query=" + Uri.encode(a.optString("query")))))
    "open_website" -> {
      val url = a.optString("url").let { if (it.startsWith("http")) it else "https://$it" }
      start(ctx, Intent(Intent.ACTION_VIEW, Uri.parse(url)), "Opened $url.")
    }
    "web_search" -> LiveTools.search(a.optString("query"))
    "get_weather" -> LiveTools.weather(a.optString("place"))
    "get_news" -> LiveTools.news(a.optString("topic"), a.optBoolean("hindi"))
    "search_past_chats" -> ChatLog.search(ctx, a.optString("query"))
    "generate_image" -> Images.generate(ctx, a.optString("prompt"), a.optString("shape", "square"))
    "battery" -> battery(ctx)
    "remember" -> {
      Memory.add(ctx, a.optString("fact"))
      "Saved."
    }
    "forget" -> "Forgot ${Memory.forget(ctx, a.optString("text"))} fact(s)."
    "gmail_search" -> gmailSearch(ctx, a.optString("query"), a.optInt("max", 5))
    "gmail_read" -> gmailRead(ctx, a.optString("id"))
    "gmail_send" -> {
      if (!ui.confirm("Send email to ${a.optString("to")}?\n“${a.optString("subject")}”")) "The user said no."
      else gmailSend(ctx, a.optString("to"), a.optString("subject"), a.optString("body"))
    }
    "calendar_events" -> calendarEvents(ctx, a.optInt("days", 1).coerceIn(1, 14))
    "calendar_add" -> {
      if (!ui.confirm("Add “${a.optString("title")}” to your calendar at ${a.optString("start").replace('T', ' ')}?")) "The user said no."
      else calendarAdd(ctx, a.optString("title"), a.optString("start"), a.optString("end"))
    }
    else -> "Unknown tool $name"
  }

  private fun hasPermission(ctx: Context, p: String) = ctx.checkSelfPermission(p) == PackageManager.PERMISSION_GRANTED

  private fun start(ctx: Context, intent: Intent, ok: String, fallback: Intent? = null): String {
    for (i in listOfNotNull(intent, fallback)) {
      try {
        ctx.startActivity(i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        return ok
      } catch (e: Exception) {
        // try the fallback
      }
    }
    return "No app on this phone can do that."
  }

  // ------------------------------------------------------------- contacts

  fun findContacts(ctx: Context, name: String): List<Pair<String, String>> {
    if (name.isBlank() || !hasPermission(ctx, Manifest.permission.READ_CONTACTS)) return emptyList()
    val out = LinkedHashMap<String, String>()
    val words = listOf(name.trim()) + name.trim().split(Regex("\\s+")).filter { it.length > 2 }
    for (w in words) {
      ctx.contentResolver.query(
        ContactsContract.CommonDataKinds.Phone.CONTENT_URI,
        arrayOf(ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME, ContactsContract.CommonDataKinds.Phone.NUMBER),
        "${ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME} LIKE ?", arrayOf("%$w%"), null,
      )?.use { c ->
        while (c.moveToNext() && out.size < 8) out.putIfAbsent(c.getString(0).orEmpty(), c.getString(1).orEmpty())
      }
      if (out.isNotEmpty()) break
    }
    return out.toList()
  }

  /** (display name, number) for a name or a number the user said. */
  private fun resolve(ctx: Context, who: String): Pair<String, String>? {
    val digits = who.filter { it.isDigit() || it == '+' }
    if (digits.count { it.isDigit() } >= 6 && digits.length >= who.count { !it.isWhitespace() && it != '-' } - 1) return who to digits
    val matches = findContacts(ctx, who)
    return matches.firstOrNull { it.first.equals(who, ignoreCase = true) } ?: matches.firstOrNull()
  }

  private fun call(ctx: Context, who: String, ui: NovaBrain.Ui): String {
    val (name, number) = resolve(ctx, who) ?: return "I couldn't find $who in your contacts."
    if (!ui.confirm("Call $name ($number)?")) return "The user said no."
    if (hasPermission(ctx, Manifest.permission.CALL_PHONE)) {
      ctx.getSystemService(TelecomManager::class.java).placeCall(Uri.fromParts("tel", number, null), null)
      return "Calling $name."
    }
    return start(ctx, Intent(Intent.ACTION_DIAL, Uri.parse("tel:$number")), "Opened the dialer for $name.")
  }

  private fun sms(ctx: Context, who: String, message: String, ui: NovaBrain.Ui): String {
    val (name, number) = resolve(ctx, who) ?: return "I couldn't find $who in your contacts."
    if (!ui.confirm("Send SMS to $name?\n“$message”")) return "The user said no."
    if (hasPermission(ctx, Manifest.permission.SEND_SMS)) {
      val manager = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) ctx.getSystemService(SmsManager::class.java)
      else {
        @Suppress("DEPRECATION")
        SmsManager.getDefault()
      }
      manager.sendMultipartTextMessage(number, null, manager.divideMessage(message), null, null)
      return "SMS sent to $name."
    }
    return start(ctx, Intent(Intent.ACTION_SENDTO, Uri.parse("smsto:$number")).putExtra("sms_body", message), "Opened messages for $name.")
  }

  private fun whatsapp(ctx: Context, who: String, message: String): String {
    val (name, number) = resolve(ctx, who) ?: return "I couldn't find $who in your contacts."
    var digits = number.filter { it.isDigit() }
    if (digits.length == 10) digits = "91$digits"  // Indian mobile without country code
    if (digits.startsWith("0") && digits.length == 11) digits = "91" + digits.drop(1)
    val uri = Uri.parse("https://wa.me/$digits?text=" + URLEncoder.encode(message, "UTF-8"))
    return start(ctx, Intent(Intent.ACTION_VIEW, uri).setPackage("com.whatsapp"),
      "WhatsApp is open with the message to $name - tap send.", Intent(Intent.ACTION_VIEW, uri))
  }

  // ---------------------------------------------------------------- device

  private fun openApp(ctx: Context, name: String): String {
    val pm = ctx.packageManager
    val launchers = pm.queryIntentActivities(Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER), 0)
    val want = name.lowercase().trim()
    val best = launchers.map { it to it.loadLabel(pm).toString() }
      .maxByOrNull { (_, label) ->
        val l = label.lowercase()
        when {
          l == want -> 100
          l.startsWith(want) -> 80
          l.contains(want) -> 60
          want.contains(l) && l.length > 2 -> 40
          else -> 0
        }
      }
    if (best == null) return "I couldn't find an app called $name."
    val l = best.second.lowercase()
    if (!(l == want || l.startsWith(want) || l.contains(want) || (want.contains(l) && l.length > 2))) return "I couldn't find an app called $name."
    val intent = pm.getLaunchIntentForPackage(best.first.activityInfo.packageName) ?: return "I couldn't open ${best.second}."
    return start(ctx, intent, "Opened ${best.second}.")
  }

  private fun torch(ctx: Context, on: Boolean): String {
    val cm = ctx.getSystemService(CameraManager::class.java)
    val id = cm.cameraIdList.firstOrNull { cm.getCameraCharacteristics(it).get(CameraCharacteristics.FLASH_INFO_AVAILABLE) == true }
      ?: return "This phone has no flashlight."
    cm.setTorchMode(id, on)
    return if (on) "Flashlight on." else "Flashlight off."
  }

  private fun volume(ctx: Context, percent: Int): String {
    val am = ctx.getSystemService(AudioManager::class.java)
    val max = am.getStreamMaxVolume(AudioManager.STREAM_MUSIC)
    am.setStreamVolume(AudioManager.STREAM_MUSIC, (max * percent.coerceIn(0, 100) / 100f).toInt(), AudioManager.FLAG_SHOW_UI)
    return "Volume set to ${percent.coerceIn(0, 100)}%."
  }

  private fun battery(ctx: Context): String {
    val i = ctx.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
    val level = i?.getIntExtra(BatteryManager.EXTRA_LEVEL, -1) ?: -1
    val scale = i?.getIntExtra(BatteryManager.EXTRA_SCALE, 100) ?: 100
    val status = i?.getIntExtra(BatteryManager.EXTRA_STATUS, -1) ?: -1
    val charging = status == BatteryManager.BATTERY_STATUS_CHARGING || status == BatteryManager.BATTERY_STATUS_FULL
    return "Battery ${level * 100 / scale}%" + if (charging) ", charging." else "."
  }

  private fun reminder(ctx: Context, text: String, whenText: String): String {
    val at = parseLocal(whenText) ?: return "I need the time as yyyy-MM-ddTHH:mm."
    if (at.time < System.currentTimeMillis()) return "That time has already passed."
    val intent = Intent(ctx, NovaReminderReceiver::class.java).putExtra("text", text)
    val pi = PendingIntent.getBroadcast(ctx, (at.time / 1000).toInt(), intent, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
    ctx.getSystemService(AlarmManager::class.java).setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at.time, pi)
    return "Reminder set for ${SimpleDateFormat("EEE d MMM, h:mm a", Locale.getDefault()).format(at)}."
  }

  private fun parseLocal(s: String): Date? {
    for (p in listOf("yyyy-MM-dd'T'HH:mm:ss", "yyyy-MM-dd'T'HH:mm", "yyyy-MM-dd HH:mm")) {
      try {
        return SimpleDateFormat(p, Locale.US).apply { isLenient = false }.parse(s.trim())
      } catch (e: Exception) {
        // next pattern
      }
    }
    return null
  }

  private fun rfc3339(d: Date): String = SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ssXXX", Locale.US).format(d)

  // ---------------------------------------------------------------- Google

  private fun googleToken(ctx: Context): String {
    val email = WakeSettings.googleEmail(ctx) ?: throw IllegalStateException("Sign in with Google in Nova first.")
    return try {
      GoogleAuthUtil.getToken(ctx, Account(email, "com.google"), "oauth2:${scopes(ctx)}")
    } catch (e: UserRecoverableAuthException) {
      throw IllegalStateException("Open Nova and allow Gmail and Calendar access first.")
    }
  }

  private fun google(ctx: Context, method: String, url: String, body: JSONObject? = null): JSONObject {
    val req = Request.Builder().url(url).header("Authorization", "Bearer ${googleToken(ctx)}")
    if (body != null) req.method(method, body.toString().toRequestBody("application/json".toMediaType()))
    http.newCall(req.build()).execute().use { r ->
      val text = r.body?.string().orEmpty()
      if (!r.isSuccessful) throw IllegalStateException("Google said ${r.code}: ${text.take(150)}")
      return if (text.isBlank()) JSONObject() else JSONObject(text)
    }
  }

  private fun gmailSearch(ctx: Context, query: String, max: Int): String {
    val list = google(ctx, "GET", "https://gmail.googleapis.com/gmail/v1/users/me/messages?maxResults=${max.coerceIn(1, 10)}&q=" + Uri.encode(query))
    val ids = list.optJSONArray("messages") ?: return "No emails found."
    val out = StringBuilder()
    for (i in 0 until ids.length()) {
      val id = ids.getJSONObject(i).getString("id")
      val m = google(ctx, "GET", "https://gmail.googleapis.com/gmail/v1/users/me/messages/$id?format=metadata&metadataHeaders=From&metadataHeaders=Subject&metadataHeaders=Date")
      val headers = m.optJSONObject("payload")?.optJSONArray("headers") ?: JSONArray()
      fun h(n: String): String {
        for (j in 0 until headers.length()) if (headers.getJSONObject(j).optString("name") == n) return headers.getJSONObject(j).optString("value")
        return ""
      }
      out.append("id=$id | ${h("Date")} | from ${h("From")} | ${h("Subject")} | ${m.optString("snippet").take(160)}\n")
    }
    return out.toString()
  }

  private fun gmailRead(ctx: Context, id: String): String {
    val m = google(ctx, "GET", "https://gmail.googleapis.com/gmail/v1/users/me/messages/$id?format=full")
    fun walk(p: JSONObject?): String? {
      if (p == null) return null
      if (p.optString("mimeType") == "text/plain") {
        val data = p.optJSONObject("body")?.optString("data").orEmpty()
        if (data.isNotEmpty()) return String(Base64.decode(data, Base64.URL_SAFE), Charsets.UTF_8)
      }
      val parts = p.optJSONArray("parts") ?: return null
      for (i in 0 until parts.length()) walk(parts.optJSONObject(i))?.let { return it }
      return null
    }
    return (walk(m.optJSONObject("payload")) ?: m.optString("snippet")).take(3000)
  }

  private fun gmailSend(ctx: Context, to: String, subject: String, body: String): String {
    val raw = "To: $to\r\nSubject: $subject\r\nContent-Type: text/plain; charset=UTF-8\r\n\r\n$body"
    val encoded = Base64.encodeToString(raw.toByteArray(Charsets.UTF_8), Base64.URL_SAFE or Base64.NO_WRAP)
    google(ctx, "POST", "https://gmail.googleapis.com/gmail/v1/users/me/messages/send", JSONObject().put("raw", encoded))
    return "Email sent to $to."
  }

  private fun calendarEvents(ctx: Context, days: Int): String {
    val now = Date()
    val end = Date(now.time + days * 86_400_000L)
    val r = google(ctx, "GET", "https://www.googleapis.com/calendar/v3/calendars/primary/events?singleEvents=true&orderBy=startTime&maxResults=20" +
      "&timeMin=" + Uri.encode(rfc3339(now)) + "&timeMax=" + Uri.encode(rfc3339(end)))
    val items = r.optJSONArray("items") ?: return "No events."
    if (items.length() == 0) return "No events."
    val out = StringBuilder()
    for (i in 0 until items.length()) {
      val e = items.getJSONObject(i)
      val start = e.optJSONObject("start")?.let { it.optString("dateTime").ifBlank { it.optString("date") } }.orEmpty()
      out.append("$start | ${e.optString("summary")}${e.optString("location").let { if (it.isBlank()) "" else " @ $it" }}\n")
    }
    return out.toString()
  }

  private fun calendarAdd(ctx: Context, title: String, start: String, end: String): String {
    val s = parseLocal(start) ?: return "Bad start time."
    val e = parseLocal(end) ?: Date(s.time + 3_600_000L)
    val tz = TimeZone.getDefault().id
    google(ctx, "POST", "https://www.googleapis.com/calendar/v3/calendars/primary/events", JSONObject()
      .put("summary", title)
      .put("start", JSONObject().put("dateTime", rfc3339(s)).put("timeZone", tz))
      .put("end", JSONObject().put("dateTime", rfc3339(e)).put("timeZone", tz)))
    return "Added “$title” to your calendar."
  }
}
