package expo.modules.novaphone

import android.content.ContentValues
import android.content.Context
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import android.util.Base64
import android.util.Log
import java.io.File
import java.io.IOException
import java.net.URLEncoder
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.TimeUnit
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONArray
import org.json.JSONObject

/** Pictures from a description: Gemini image models (needs image quota), then the free Pollinations service. */
object Images {
  private const val TAG = "NovaImages"
  private val MODELS = listOf("gemini-3.1-flash-image", "gemini-2.5-flash-image")
  @Volatile private var geminiOffUntil = 0L  // free projects have 0 image quota: don't ask again for a while
  private val http = OkHttpClient.Builder().connectTimeout(15, TimeUnit.SECONDS).readTimeout(60, TimeUnit.SECONDS).build()

  /** Makes, saves (gallery › Pictures/Nova) and shows the picture. Returns the tool result text. */
  fun generate(ctx: Context, prompt: String, shape: String): String {
    val (bytes, service) = make(ctx, prompt, shape)
      ?: return "Couldn't create the picture: the picture services are busy or out of free quota. Please try again later."
    val uri = save(ctx, bytes, prompt)
    AppBridge.emit("image", uri.toString(), prompt)
    return "Picture created with $service and saved to the gallery (Pictures/Nova). It's shown in the chat."
  }

  private fun make(ctx: Context, prompt: String, shape: String): Pair<ByteArray, String>? {
    val ratio = when (shape) { "portrait" -> "3:4"; "landscape" -> "4:3"; else -> "1:1" }
    val key = Gemini.access(ctx)
    if (key != null && System.currentTimeMillis() > geminiOffUntil) {
      for (model in MODELS) {
        try {
          val body = JSONObject()
            .put("contents", JSONArray().put(JSONObject().put("role", "user")
              .put("parts", JSONArray().put(JSONObject().put("text", prompt)))))
            .put("generationConfig", JSONObject().put("responseModalities", JSONArray().put("TEXT").put("IMAGE"))
              .put("imageConfig", JSONObject().put("aspectRatio", ratio)))
          val parts = Gemini.postModel(key, model, body).optJSONArray("candidates")?.optJSONObject(0)
            ?.optJSONObject("content")?.optJSONArray("parts") ?: continue
          for (i in 0 until parts.length()) {
            val data = parts.optJSONObject(i)?.optJSONObject("inlineData")?.optString("data")
            if (!data.isNullOrEmpty()) return Base64.decode(data, Base64.DEFAULT) to "Gemini"
          }
        } catch (e: GeminiException) {
          Log.w(TAG, "Gemini image $model: ${e.status} ${e.message}")
          if (e.status == 404) continue
          if (e.status == 429 || e.status == 403 || e.status == 400) geminiOffUntil = System.currentTimeMillis() + 3_600_000
          break
        } catch (e: IOException) {
          Log.w(TAG, "Gemini image $model failed", e)
          break
        }
      }
    }
    val (w, h) = when (shape) { "portrait" -> 832 to 1216; "landscape" -> 1216 to 832; else -> 1024 to 1024 }
    val url = "https://image.pollinations.ai/prompt/" + URLEncoder.encode(prompt.take(900), "UTF-8").replace("+", "%20") +
      "?width=$w&height=$h&nologo=true&seed=${(0..999_999).random()}"
    return try {
      http.newCall(Request.Builder().url(url).build()).execute().use { r ->
        val type = r.header("Content-Type").orEmpty()
        if (r.isSuccessful && type.startsWith("image/")) r.body?.bytes()?.let { it to "Pollinations (free)" } else {
          Log.w(TAG, "Pollinations ${r.code} $type")
          null
        }
      }
    } catch (e: IOException) {
      Log.w(TAG, "Pollinations failed", e)
      null
    }
  }

  private fun save(ctx: Context, bytes: ByteArray, prompt: String): Uri {
    val jpg = bytes.size > 2 && bytes[0] == 0xFF.toByte() && bytes[1] == 0xD8.toByte()
    val slug = prompt.lowercase().replace(Regex("[^a-z0-9]+"), "-").trim('-').take(40).ifBlank { "image" }
    val name = SimpleDateFormat("yyyyMMdd_HHmmss", Locale.US).format(Date()) + "_" + slug + if (jpg) ".jpg" else ".png"
    val mime = if (jpg) "image/jpeg" else "image/png"
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
      val values = ContentValues().apply {
        put(MediaStore.Images.Media.DISPLAY_NAME, name)
        put(MediaStore.Images.Media.MIME_TYPE, mime)
        put(MediaStore.Images.Media.RELATIVE_PATH, Environment.DIRECTORY_PICTURES + "/Nova")
      }
      val uri = ctx.contentResolver.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, values)
        ?: throw IOException("Couldn't save the picture")
      ctx.contentResolver.openOutputStream(uri)?.use { it.write(bytes) }
      return uri
    }
    val dir = File(ctx.getExternalFilesDir(Environment.DIRECTORY_PICTURES), "Nova").apply { mkdirs() }
    val file = File(dir, name).apply { writeBytes(bytes) }
    return Uri.fromFile(file)
  }
}
