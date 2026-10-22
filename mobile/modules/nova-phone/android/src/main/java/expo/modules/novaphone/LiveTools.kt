package expo.modules.novaphone

import android.content.Context
import android.util.Base64
import android.util.Log
import java.net.URLEncoder
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.TimeUnit
import javax.xml.parsers.DocumentBuilderFactory
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONArray
import org.json.JSONObject

/**
 * Live answers with no API key (same sources as the PC app): Open-Meteo weather, Google News RSS headlines,
 * Bing results + Wikipedia for web search. Google Search grounding has no free quota, so without these Nova
 * could only say "I can't check that".
 */
object LiveTools {
  private const val TAG = "NovaLive"
  private const val UA = "Mozilla/5.0 (Linux; Android 15) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Mobile Safari/537.36"
  private val http = OkHttpClient.Builder().connectTimeout(12, TimeUnit.SECONDS).readTimeout(15, TimeUnit.SECONDS).build()
  private val WMO = mapOf(0 to "clear sky", 1 to "mainly clear", 2 to "partly cloudy", 3 to "overcast", 45 to "fog", 48 to "fog",
    51 to "light drizzle", 53 to "drizzle", 55 to "heavy drizzle", 61 to "light rain", 63 to "rain", 65 to "heavy rain",
    80 to "light showers", 81 to "showers", 82 to "heavy showers", 95 to "thunderstorm", 96 to "thunderstorm with hail", 99 to "thunderstorm with hail")

  private fun enc(s: String) = URLEncoder.encode(s, "UTF-8")

  private fun get(url: String, ua: String = UA): String {
    val req = Request.Builder().url(url).header("User-Agent", ua).header("Accept-Language", "en-IN,en;q=0.9").build()
    http.newCall(req).execute().use { r -> return r.body?.string().orEmpty() }
  }

  private fun clean(s: String) = android.text.Html.fromHtml(s, android.text.Html.FROM_HTML_MODE_LEGACY).toString()
    .replace(Regex("\\s+"), " ").trim()

  fun weather(place: String): String {
    val geo = JSONObject(get("https://geocoding-api.open-meteo.com/v1/search?count=5&name=" + enc(place.ifBlank { "Pune" })))
    val results = geo.optJSONArray("results") ?: return "I couldn't find a place called $place."
    var p = results.getJSONObject(0)
    for (i in 0 until results.length()) if (results.getJSONObject(i).optString("country_code") == "IN") { p = results.getJSONObject(i); break }
    val w = JSONObject(get("https://api.open-meteo.com/v1/forecast?latitude=${p.getDouble("latitude")}&longitude=${p.getDouble("longitude")}" +
      "&timezone=auto&forecast_days=3&current=temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m" +
      "&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"))
    val c = w.getJSONObject("current")
    val d = w.getJSONObject("daily")
    val out = StringBuilder("${p.optString("name")}, ${p.optString("admin1")} now: ${WMO[c.optInt("weather_code")] ?: "?"}, " +
      "${c.optDouble("temperature_2m")}°C (feels ${c.optDouble("apparent_temperature")}°C), humidity ${c.optInt("relative_humidity_2m")}%, " +
      "wind ${c.optDouble("wind_speed_10m")} km/h.")
    val days = d.getJSONArray("time")
    for (i in 0 until days.length()) {
      val label = listOf("Today", "Tomorrow").getOrElse(i) { days.getString(i) }
      out.append(" $label: ${WMO[d.getJSONArray("weather_code").optInt(i)] ?: "?"}, ${d.getJSONArray("temperature_2m_min").optDouble(i)}-" +
        "${d.getJSONArray("temperature_2m_max").optDouble(i)}°C, rain chance ${d.getJSONArray("precipitation_probability_max").optInt(i)}%.")
    }
    return out.toString()
  }

  fun news(topic: String, hindi: Boolean = false): String {
    val lang = if (hindi) "hl=hi&gl=IN&ceid=IN:hi" else "hl=en-IN&gl=IN&ceid=IN:en"
    val url = if (topic.isBlank()) "https://news.google.com/rss?$lang" else "https://news.google.com/rss/search?q=${enc(topic)}&$lang"
    val doc = DocumentBuilderFactory.newInstance().newDocumentBuilder().parse(get(url).byteInputStream())
    val items = doc.getElementsByTagName("item")
    val lines = (0 until minOf(items.length, 10)).map { i ->
      val el = items.item(i) as org.w3c.dom.Element
      "${i + 1}. ${el.getElementsByTagName("title").item(0)?.textContent} (${el.getElementsByTagName("pubDate").item(0)?.textContent})"
    }
    return if (lines.isEmpty()) "No headlines found." else "Headlines from Google News:\n" + lines.joinToString("\n")
  }

  private fun realUrl(url: String): String {
    val u = Regex("[?&]u=a1([^&]+)").find(url)?.groupValues?.get(1) ?: return url
    return try { String(Base64.decode(u, Base64.URL_SAFE or Base64.NO_PADDING or Base64.NO_WRAP)) } catch (e: IllegalArgumentException) { url }
  }

  fun search(query: String): String {
    val lines = ArrayList<String>()
    try {
      val html = get("https://www.bing.com/search?q=${enc(query)}&form=QBLH&setlang=en-IN&cc=IN")
      for (block in html.split("<li class=\"b_algo\"").drop(1).take(6)) {
        val a = Regex("<h2[^>]*>\\s*<a[^>]+href=\"([^\"]+)\"[^>]*>(.*?)</a>", RegexOption.DOT_MATCHES_ALL).find(block) ?: continue
        val p = Regex("<p[^>]*>(.*?)</p>", RegexOption.DOT_MATCHES_ALL).find(block)
        lines.add("${lines.size + 1}. ${clean(a.groupValues[2])} - ${clean(p?.groupValues?.get(1) ?: "")} [${realUrl(clean(a.groupValues[1]))}]")
      }
    } catch (e: Exception) {
      Log.w(TAG, "bing failed", e)
    }
    try {
      val s = JSONObject(get("https://en.wikipedia.org/w/api.php?action=query&list=search&format=json&srlimit=1&srsearch=${enc(query)}", "NovaAssistant/1.0"))
      val title = s.optJSONObject("query")?.optJSONArray("search")?.optJSONObject(0)?.optString("title")
      if (!title.isNullOrBlank()) {
        val e = JSONObject(get("https://en.wikipedia.org/w/api.php?action=query&prop=extracts&explaintext=1&exchars=2000&format=json&titles=${enc(title)}", "NovaAssistant/1.0"))
        val pages = e.optJSONObject("query")?.optJSONObject("pages")
        val extract = pages?.keys()?.asSequence()?.firstOrNull()?.let { pages.optJSONObject(it)?.optString("extract") }.orEmpty()
        if (extract.isNotBlank()) lines.add("Wikipedia - $title: ${extract.take(2000)}")
      }
    } catch (e: Exception) {
      Log.w(TAG, "wikipedia failed", e)
    }
    return if (lines.isEmpty()) "The search found nothing (or the internet is down)." else "Search results for '$query':\n" + lines.joinToString("\n")
  }
}

/** Every exchange, kept on the phone (last 400) so Nova can answer "what did I ask yesterday?". */
object ChatLog {
  private fun prefs(ctx: Context) = ctx.getSharedPreferences("nova_chatlog", Context.MODE_PRIVATE)
  private fun all(ctx: Context) = JSONArray(prefs(ctx).getString("log", "[]"))

  @Synchronized
  fun add(ctx: Context, who: String, text: String) {
    if (text.isBlank()) return
    val list = all(ctx)
    list.put(JSONObject().put("at", System.currentTimeMillis()).put("who", who).put("text", text.take(1500)))
    val keep = JSONArray()
    for (i in maxOf(0, list.length() - 400) until list.length()) keep.put(list.get(i))
    prefs(ctx).edit().putString("log", keep.toString()).apply()
  }

  fun clear(ctx: Context) {
    prefs(ctx).edit().clear().apply()
  }

  fun search(ctx: Context, query: String): String {
    val words = query.lowercase().split(Regex("\\s+")).filter { it.length > 2 }
    val fmt = SimpleDateFormat("EEE d MMM HH:mm", Locale.ENGLISH)
    val list = all(ctx)
    val hits = (0 until list.length()).map { list.getJSONObject(it) }
      .filter { m -> words.isEmpty() || words.any { m.optString("text").lowercase().contains(it) } }
      .takeLast(12)
      .map { m -> "[${fmt.format(Date(m.optLong("at")))}] ${if (m.optString("who") == "user") "User" else "Nova"}: ${m.optString("text").take(300)}" }
    return hits.joinToString("\n").ifBlank { "Nothing found in past chats." }
  }
}
