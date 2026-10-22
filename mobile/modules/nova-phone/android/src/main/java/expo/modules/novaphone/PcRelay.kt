package expo.modules.novaphone

import android.content.Context
import android.util.Log
import com.google.android.gms.tasks.Tasks
import com.google.firebase.FirebaseApp
import com.google.firebase.auth.FirebaseAuth
import java.util.concurrent.TimeUnit
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject

/**
 * One brain: when Nova on the owner's PC is online, the phone sends its questions there (same memory, skills,
 * agent and PC control) through the Firebase Realtime Database mailbox nova/<uid>/... (see nova/core/relay.py).
 * While waiting, it runs the phone actions the PC asks for (nova/<uid>/phone/<id>) and shows Allow/Deny.
 * Falls back to the phone's own brain when the PC is off, the user isn't signed in, or anything fails.
 */
object PcRelay {
  private const val TAG = "NovaPcRelay"
  private const val DB = "https://nova-assistant-1014430-default-rtdb.asia-southeast1.firebasedatabase.app"
  private const val PREFS = "nova_pc_relay"
  private val JSON = "application/json".toMediaType()
  private val http = OkHttpClient.Builder().connectTimeout(10, TimeUnit.SECONDS).readTimeout(20, TimeUnit.SECONDS).build()
  @Volatile private var onlineUntil = 0L
  @Volatile private var checkedAt = 0L

  fun enabled(ctx: Context) = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getBoolean("use_pc", true)
  fun setEnabled(ctx: Context, on: Boolean) {
    ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putBoolean("use_pc", on).apply()
  }

  private data class Session(val uid: String, val token: String)

  private fun session(ctx: Context): Session? {
    return try {
      if (FirebaseApp.getApps(ctx).isEmpty()) return null
      val user = FirebaseAuth.getInstance().currentUser ?: return null
      val token = Tasks.await(user.getIdToken(false), 8, TimeUnit.SECONDS).token ?: return null
      Session(user.uid, token)
    } catch (e: Exception) {
      Log.w(TAG, "no Firebase session: ${e.message}")
      null
    }
  }

  private fun url(s: Session, path: String) = "$DB/nova/${s.uid}/$path.json?auth=${s.token}"

  private fun get(s: Session, path: String): Any? {
    http.newCall(Request.Builder().url(url(s, path)).build()).execute().use { r ->
      val body = r.body?.string().orEmpty()
      if (!r.isSuccessful || body == "null" || body.isBlank()) return null
      return org.json.JSONTokener(body).nextValue()
    }
  }

  private fun send(s: Session, method: String, path: String, value: Any?): String {
    val body = (if (value is String) JSONObject.quote(value) else value.toString()).toRequestBody(JSON)
    val req = Request.Builder().url(url(s, path)).method(method, if (method == "DELETE") null else body).build()
    http.newCall(req).execute().use { r -> return r.body?.string().orEmpty() }
  }

  /** Is Nova on the PC answering right now? (heartbeat younger than 100 s; cached for 20 s) */
  fun pcOnline(ctx: Context): Boolean {
    if (!enabled(ctx)) return false
    val now = System.currentTimeMillis()
    if (now - checkedAt < 20_000) return now < onlineUntil
    checkedAt = now
    val s = session(ctx) ?: return false
    return try {
      val pc = get(s, "pc") as? JSONObject
      val fresh = pc != null && pc.optBoolean("online") && now - pc.optLong("at") < 100_000
      onlineUntil = if (fresh) pc!!.optLong("at") + 100_000 else 0L
      fresh
    } catch (e: Exception) {
      Log.w(TAG, "pc status failed: ${e.message}")
      false
    }
  }

  /** Ask Nova on the PC. Returns the answer (with which agents worked), or null to fall back to the phone's brain. */
  fun ask(ctx: Context, text: String, ui: NovaBrain.Ui): String? {
    if (!pcOnline(ctx)) return null
    val s = session(ctx) ?: return null
    return try {
      val created = JSONObject(send(s, "POST", "inbox", JSONObject().put("text", text).put("from", "phone")
        .put("at", JSONObject().put(".sv", "timestamp"))))
      val id = created.optString("name").ifBlank { return null }
      ui.status("Asking Nova on your PC…")
      val deadline = System.currentTimeMillis() + 240_000
      val handled = HashSet<String>()
      while (System.currentTimeMillis() < deadline) {
        Thread.sleep(1000)
        runPhoneCommands(ctx, s, ui, handled)
        (get(s, "confirm/$id") as? JSONObject)?.let { c ->
          if (c.has("question") && !c.has("answer") && handled.add("confirm-$id")) {
            send(s, "PUT", "confirm/$id/answer", ui.confirm(c.optString("question")))
          }
        }
        val out = get(s, "outbox/$id") as? JSONObject ?: continue
        if (out.has("text")) {
          send(s, "DELETE", "outbox/$id", null)
          return out.optString("text")
        }
        out.optString("status").takeIf { it.isNotBlank() }?.let { ui.status(it) }
      }
      "Nova on your PC didn't answer in time."
    } catch (e: InterruptedException) {
      throw e
    } catch (e: Exception) {
      Log.w(TAG, "PC relay failed, using the phone's brain: ${e.message}")
      onlineUntil = 0L
      null
    }
  }

  /** Phone actions requested by Nova on the PC (torch, alarm, WhatsApp...), run with the phone's own tools. */
  private fun runPhoneCommands(ctx: Context, s: Session, ui: NovaBrain.Ui, handled: MutableSet<String>) {
    val cmds = get(s, "phone") as? JSONObject ?: return
    for (cmdId in cmds.keys()) {
      val cmd = cmds.optJSONObject(cmdId) ?: continue
      if (cmd.has("result") || !handled.add(cmdId)) continue
      val action = cmd.optString("action")
      val allowed = (0 until PhoneTools.declarations(ctx).length()).any { PhoneTools.declarations(ctx).getJSONObject(it).optString("name") == action }
      val result = if (!allowed) "This phone can't do '$action'." else try {
        ui.status(PhoneTools.describe(action, cmd.optJSONObject("args") ?: JSONObject()))
        PhoneTools.run(ctx, action, cmd.optJSONObject("args") ?: JSONObject(), ui)
      } catch (e: Exception) {
        "Error: ${e.message}"
      }
      send(s, "PUT", "phone/$cmdId/result", result)
    }
  }
}
