package expo.modules.novaphone

import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.util.Base64
import java.io.IOException
import java.security.MessageDigest
import java.util.concurrent.TimeUnit
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject

class GeminiException(message: String, val status: Int) : IOException(message)

/**
 * Google Gemini, like ChatGPT: by default through **Firebase AI Logic** — the Gemini key lives in the
 * Firebase project (never in the app); the app only sends its public Firebase id. A personal Gemini key
 * (Settings) is used only if this build has no Firebase.
 */
object Gemini {
  /** How to reach Gemini: Firebase AI Logic (firebaseProject set) or the Gemini API with the owner's key. */
  data class Access(val apiKey: String, val firebaseProject: String?, val pkg: String, val cert: String,
                    val ctx: Context? = null)

  // fastest first; the others are fallbacks when Google is overloaded (503), rate-limits (429)
  // or doesn't offer a model to this project (404)
  private val MODELS = listOf("gemini-flash-lite-latest", "gemini-3.5-flash-lite", "gemini-2.5-flash-lite", "gemini-flash-latest")
  private val RETRY = setOf(429, 500, 503, 504)

  fun access(ctx: Context): Access? {
    val res = ctx.resources
    fun str(name: String): String? = res.getIdentifier(name, "string", ctx.packageName).takeIf { it != 0 }?.let { res.getString(it) }
    val fbKey = str("google_api_key")
    val project = str("project_id")
    if (!fbKey.isNullOrBlank() && !project.isNullOrBlank()) {
      return Access(fbKey, project, ctx.packageName, certSha1(ctx), ctx.applicationContext)
    }
    val own = WakeSettings.geminiKey(ctx) ?: return null
    return Access(own, null, ctx.packageName, "")
  }

  /** The app's signing certificate (Firebase's Android key can be restricted to it). */
  private fun certSha1(ctx: Context): String = try {
    val pm = ctx.packageManager
    @Suppress("DEPRECATION")
    val sig = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
      pm.getPackageInfo(ctx.packageName, PackageManager.GET_SIGNING_CERTIFICATES).signingInfo?.apkContentsSigners?.firstOrNull()
    } else {
      pm.getPackageInfo(ctx.packageName, PackageManager.GET_SIGNATURES).signatures?.firstOrNull()
    }
    sig?.let { s -> MessageDigest.getInstance("SHA-1").digest(s.toByteArray()).joinToString("") { "%02X".format(it) } }.orEmpty()
  } catch (e: Exception) {
    ""
  }

  private val client = OkHttpClient.Builder()
    .connectTimeout(15, TimeUnit.SECONDS)
    .readTimeout(90, TimeUnit.SECONDS)  // image models and big files are slow
    .build()

  fun generate(key: Access, body: JSONObject): JSONObject {
    var last: IOException? = null
    for (model in MODELS) {
      for (attempt in 0 until 2) {
        try {
          return post(key, model, body)
        } catch (e: GeminiException) {
          last = e
          if (e.status == 404) break  // model not offered here: try the next one
          if (e.status !in RETRY) throw e
        } catch (e: IOException) {
          last = e
        }
        Thread.sleep(700L * (attempt + 1))
      }
    }
    throw last ?: IOException("Gemini is unavailable")
  }

  /** One call to one model (no fallbacks), e.g. an image model. */
  fun postModel(key: Access, model: String, body: JSONObject): JSONObject = post(key, model, body)

  private fun post(key: Access, model: String, body: JSONObject): JSONObject {
    val url = if (key.firebaseProject != null) {
      "https://firebasevertexai.googleapis.com/v1beta/projects/${key.firebaseProject}/models/$model:generateContent"
    } else {
      "https://generativelanguage.googleapis.com/v1beta/models/$model:generateContent"
    }
    val builder = Request.Builder()
      .url(url)
      .header("x-goog-api-key", key.apiKey)
    if (key.firebaseProject != null) {
      builder.header("X-Android-Package", key.pkg)
      if (key.cert.isNotEmpty()) builder.header("X-Android-Cert", key.cert)
      key.ctx?.let { AppCheck.token(it) }?.let { builder.header("X-Firebase-AppCheck", it) }
    }
    val request = builder.post(body.toString().toRequestBody("application/json".toMediaType())).build()
    client.newCall(request).execute().use { r ->
      val text = r.body?.string().orEmpty()
      if (!r.isSuccessful) {
        val message = try {
          JSONObject(text).getJSONObject("error").optString("message")
        } catch (e: Exception) {
          text.take(200)
        }
        throw GeminiException(message.ifBlank { "HTTP ${r.code}" }, r.code)
      }
      return JSONObject(text)
    }
  }

  /** The text parts of the first answer. */
  fun textOf(response: JSONObject): String {
    val parts = response.optJSONArray("candidates")?.optJSONObject(0)
      ?.optJSONObject("content")?.optJSONArray("parts") ?: return ""
    val out = StringBuilder()
    for (i in 0 until parts.length()) out.append(parts.optJSONObject(i)?.optString("text").orEmpty())
    return out.toString().trim()
  }

  fun transcribe(key: Access, wav: ByteArray): String {
    val parts = JSONArray()
      .put(JSONObject().put("inlineData", JSONObject().put("mimeType", "audio/wav")
        .put("data", Base64.encodeToString(wav, Base64.NO_WRAP))))
      .put(JSONObject().put("text",
        "Transcribe this audio exactly as spoken. The speaker may use English, Hindi, Marathi or a mix " +
          "(Hinglish). Write Hindi and Hinglish in Roman script, Marathi in Devanagari. " +
          "Return only the transcript. If there is no speech, return nothing."))
    val body = JSONObject()
      .put("contents", JSONArray().put(JSONObject().put("role", "user").put("parts", parts)))
      .put("generationConfig", JSONObject().put("temperature", 0))
    return textOf(generate(key, body)).trim().trim('"')
  }

  /** Answer with Google Search grounding (news, weather, prices, anything current). */
  fun webSearch(key: Access, query: String): String {
    val body = JSONObject()
      .put("contents", JSONArray().put(JSONObject().put("role", "user")
        .put("parts", JSONArray().put(JSONObject().put("text",
          "Search the web and answer briefly with the key facts: $query")))))
    val grounded = JSONObject(body.toString())
      .put("tools", JSONArray().put(JSONObject().put("google_search", JSONObject())))
    return try {
      textOf(post(key, MODELS.first(), grounded)).ifBlank { "No results." }
    } catch (e: GeminiException) {
      // Search grounding has its own quota (0 on new free-tier projects): answer from the model's knowledge
      if (e.status != 429 && e.status !in RETRY) throw e
      "(Live web search is unavailable right now; this answer may be out of date.) " +
        textOf(generate(key, body)).ifBlank { "No results." }
    }
  }
}
