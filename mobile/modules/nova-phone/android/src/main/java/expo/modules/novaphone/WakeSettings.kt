package expo.modules.novaphone

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * Nova's settings on the phone. The Gemini API key is encrypted with a key that never leaves
 * the Android Keystore.
 */
object WakeSettings {
  private const val PREFS = "nova_wake"
  private const val KEY_ALIAS = "nova_wake_token_key"

  private fun prefs(context: Context) = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

  // ------------------------------------------------------------ Gemini key

  fun setGeminiKey(context: Context, key: String) {
    val p = prefs(context).edit()
    if (key.isBlank()) p.remove("gemini") else p.putString("gemini", encrypt(key.trim()))
    p.apply()
  }

  fun geminiKey(context: Context): String? = prefs(context).getString("gemini", null)?.let { decrypt(it) }

  /** Forget the personal Gemini key, the Google account and the user's name (account deletion). */
  fun clearPersonalKey(context: Context) {
    prefs(context).edit().remove("gemini").remove("google_email").remove("user_name").apply()
  }

  // ---------------------------------------------------------------- account

  fun setGoogleAccount(context: Context, email: String, name: String) {
    prefs(context).edit().putString("google_email", email.ifBlank { null }).putString("user_name", name).apply()
  }

  fun googleEmail(context: Context): String? = prefs(context).getString("google_email", null)

  fun userName(context: Context): String = prefs(context).getString("user_name", "").orEmpty()

  /** Personality (CE-7): the assistant's name and persona (friendly | formal | funny | crisp). */
  fun setPersonality(context: Context, assistantName: String, persona: String) {
    prefs(context).edit().putString("assistant_name", assistantName.ifBlank { "Nova" }).putString("persona", persona).apply()
  }

  fun assistantName(context: Context): String = prefs(context).getString("assistant_name", "Nova").orEmpty().ifBlank { "Nova" }

  fun persona(context: Context): String = prefs(context).getString("persona", "friendly").orEmpty()

  /** "Hey Nova" also while the app is closed (survives reboots; the boot receiver checks it). */
  fun isEnabled(context: Context) = prefs(context).getBoolean("enabled", false)

  fun setEnabled(context: Context, on: Boolean) {
    prefs(context).edit().putBoolean("enabled", on).apply()
  }

  // ------------------------------------------------------------ keystore

  private fun key(): SecretKey {
    val ks = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
    (ks.getKey(KEY_ALIAS, null) as? SecretKey)?.let { return it }
    val gen = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
    gen.init(
      KeyGenParameterSpec.Builder(KEY_ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
        .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
        .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
        .build()
    )
    return gen.generateKey()
  }

  private fun encrypt(plain: String): String {
    val cipher = Cipher.getInstance("AES/GCM/NoPadding")
    cipher.init(Cipher.ENCRYPT_MODE, key())
    val out = cipher.iv + cipher.doFinal(plain.toByteArray(Charsets.UTF_8))
    return Base64.encodeToString(out, Base64.NO_WRAP)
  }

  private fun decrypt(stored: String): String? = try {
    val data = Base64.decode(stored, Base64.NO_WRAP)
    val cipher = Cipher.getInstance("AES/GCM/NoPadding")
    cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, data, 0, 12))
    String(cipher.doFinal(data, 12, data.size - 12), Charsets.UTF_8)
  } catch (e: Exception) {
    null  // key reset (e.g. app data cleared) - the app asks for the key again
  }
}
