package expo.modules.novaphone

import android.content.Context
import android.net.Uri
import android.util.Base64
import java.io.ByteArrayInputStream
import java.util.zip.ZipInputStream
import org.json.JSONArray
import org.json.JSONObject

/**
 * Files attached in the chat (any type). Photos, PDFs, audio and video go to Gemini as they are;
 * Word / Excel / PowerPoint / OpenDocument and text or code files are read into text here.
 */
object Attachments {
  class Att(val name: String, val mime: String, val kind: String, val size: Long, val bytes: ByteArray?, val text: String?)

  private const val INLINE_MAX = 15L * 1024 * 1024  // Gemini takes ~20 MB per request in total
  private const val READ_MAX = 60L * 1024 * 1024
  private const val MAX_TEXT = 60_000
  private val TEXT_EXT = Regex("\\.(txt|md|csv|tsv|json|xml|html?|css|m?js|ts|tsx|jsx|py|java|kt|c|h|cpp|cs|go|rs|rb|php|swift|sql|sh|bat|ps1|ya?ml|toml|ini|cfg|log|srt|vtt|tex|dart|lua|r|scss|vue|ipynb)$", RegexOption.IGNORE_CASE)
  private val OFFICE_EXT = Regex("\\.(docx|xlsx|pptx|odt|ods|odp|docm|xlsm|pptm)$", RegexOption.IGNORE_CASE)

  fun kindOf(name: String, mime: String): String = when {
    mime.startsWith("image/") -> "image"
    mime == "application/pdf" || name.endsWith(".pdf", true) -> "pdf"
    mime.startsWith("audio/") -> "audio"
    mime.startsWith("video/") -> "video"
    OFFICE_EXT.containsMatchIn(name) -> "document"
    mime.startsWith("text/") || TEXT_EXT.containsMatchIn(name) -> "text"
    else -> "other"
  }

  /** files: JSON [{uri, name, mime, size}] from the app's file picker. */
  fun load(ctx: Context, filesJson: String): List<Att> {
    val arr = JSONArray(filesJson)
    var inlineBudget = INLINE_MAX
    return (0 until arr.length()).map { i ->
      val f = arr.getJSONObject(i)
      val name = f.optString("name", "file")
      val mime = f.optString("mime").ifBlank { "application/octet-stream" }
      val kind = kindOf(name, mime)
      val size = f.optLong("size", -1)
      try {
        if (size > READ_MAX) return@map Att(name, mime, kind, size, null, "(File too large to read: ${size / 1048576} MB.)")
        val bytes = ctx.contentResolver.openInputStream(Uri.parse(f.getString("uri")))?.use { it.readBytes() }
          ?: return@map Att(name, mime, kind, size, null, "(Couldn't open this file.)")
        when (kind) {
          "image", "pdf", "audio", "video" -> if (bytes.size <= inlineBudget) {
            inlineBudget -= bytes.size
            Att(name, mime, kind, bytes.size.toLong(), bytes, null)
          } else Att(name, mime, kind, bytes.size.toLong(), null,
            "(Too large to send from the phone: ${bytes.size / 1048576} MB; the limit is 15 MB in total.)")
          "document" -> Att(name, mime, kind, bytes.size.toLong(), null, cut(officeText(name, bytes)))
          "text" -> Att(name, mime, kind, bytes.size.toLong(), null, cut(String(bytes, Charsets.UTF_8).removePrefix("\uFEFF")))
          else -> Att(name, mime, kind, bytes.size.toLong(), null, "(Binary file: its contents can't be read. Only the name and size are known.)")
        }
      } catch (e: Exception) {
        Att(name, mime, kind, size, null, "(Couldn't read this file: ${e.message})")
      }
    }
  }

  /** Gemini parts for the files: inline media first, then one text part describing the rest. */
  fun parts(files: List<Att>): JSONArray {
    val parts = JSONArray()
    val blocks = StringBuilder()
    for (f in files) {
      if (f.bytes != null) {
        parts.put(JSONObject().put("inlineData", JSONObject().put("mimeType", f.mime)
          .put("data", Base64.encodeToString(f.bytes, Base64.NO_WRAP))))
      } else {
        blocks.append("<file name=\"${f.name}\" type=\"${f.kind}\" size=\"${f.size} bytes\">\n${f.text.orEmpty()}\n</file>\n")
      }
    }
    if (blocks.isNotEmpty()) parts.put(JSONObject().put("text", "The user attached these files:\n$blocks"))
    return parts
  }

  private fun cut(text: String) = if (text.length <= MAX_TEXT) text else text.take(MAX_TEXT) + "\n[... cut: ${text.length} characters in total]"

  // ------------------------------------------------------------------ Office files (zip + XML)

  private fun unzip(bytes: ByteArray, keep: (String) -> Boolean): Map<String, String> {
    val out = HashMap<String, String>()
    ZipInputStream(ByteArrayInputStream(bytes)).use { z ->
      while (true) {
        val e = z.nextEntry ?: break
        if (!e.isDirectory && keep(e.name)) out[e.name] = String(z.readBytes(), Charsets.UTF_8)
      }
    }
    return out
  }

  private fun unescape(s: String) = s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", "\"")
    .replace("&apos;", "'").replace("&#39;", "'").replace("&amp;", "&")

  private fun xmlText(xml: String, paraTags: List<String>): String {
    var x = xml
    for (t in paraTags) x = x.replace("</$t>", "\n")
    x = x.replace(Regex("<(w:tab|text:tab)\\s*/>"), "\t").replace(Regex("<[^>]+>"), "")
    return unescape(x).replace(Regex("\n{3,}"), "\n\n").trim()
  }

  private fun num(n: String) = Regex("(\\d+)\\.xml$").find(n)?.groupValues?.get(1)?.toInt() ?: 0

  fun officeText(name: String, bytes: ByteArray): String {
    val ext = name.substringAfterLast('.').lowercase()
    return when {
      ext.startsWith("doc") -> xmlText(unzip(bytes) { it == "word/document.xml" }["word/document.xml"].orEmpty(), listOf("w:p"))
      ext.startsWith("ppt") -> {
        val slides = unzip(bytes) { Regex("^ppt/slides/slide\\d+\\.xml$").matches(it) }
        slides.keys.sortedBy { num(it) }.mapIndexed { i, n -> "--- Slide ${i + 1} ---\n" + xmlText(slides[n]!!, listOf("a:p")) }.joinToString("\n")
      }
      ext.startsWith("xls") -> {
        val files = unzip(bytes) { it == "xl/sharedStrings.xml" || it == "xl/workbook.xml" || Regex("^xl/worksheets/sheet\\d+\\.xml$").matches(it) }
        val shared = Regex("<si>(.*?)</si>", RegexOption.DOT_MATCHES_ALL).findAll(files["xl/sharedStrings.xml"].orEmpty())
          .map { xmlText(it.groupValues[1], emptyList()) }.toList()
        val names = Regex("<sheet [^>]*name=\"([^\"]+)\"").findAll(files["xl/workbook.xml"].orEmpty()).map { unescape(it.groupValues[1]) }.toList()
        files.keys.filter { it.startsWith("xl/worksheets/") }.sortedBy { num(it) }.mapIndexed { i, n ->
          val rows = Regex("<row[^>]*>(.*?)</row>", RegexOption.DOT_MATCHES_ALL).findAll(files[n]!!).take(3000).map { row ->
            Regex("<c([^>]*?)(?:/>|>(.*?)</c>)", RegexOption.DOT_MATCHES_ALL).findAll(row.groupValues[1]).map { c ->
              val attrs = c.groupValues[1]
              val body = c.groupValues[2]
              val v = Regex("<v>(.*?)</v>", RegexOption.DOT_MATCHES_ALL).find(body)?.groupValues?.get(1)
              val t = Regex("\\bt=\"(\\w+)\"").find(attrs)?.groupValues?.get(1)
              when {
                t == "s" && v != null -> shared.getOrElse(v.toInt()) { "" }
                t == "inlineStr" -> xmlText(body, emptyList())
                else -> v?.let { unescape(it) }.orEmpty()
              }
            }.joinToString("\t")
          }.joinToString("\n")
          "--- Sheet: ${names.getOrElse(i) { "Sheet${i + 1}" }} ---\n$rows"
        }.joinToString("\n")
      }
      else -> xmlText(unzip(bytes) { it == "content.xml" }["content.xml"].orEmpty(), listOf("text:p", "text:h", "table:table-row"))
    }
  }
}
