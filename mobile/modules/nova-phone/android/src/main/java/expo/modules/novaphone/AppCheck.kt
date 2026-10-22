package expo.modules.novaphone

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.util.Log
import com.google.android.gms.tasks.Tasks
import com.google.firebase.FirebaseApp
import com.google.firebase.appcheck.FirebaseAppCheck
import com.google.firebase.appcheck.debug.DebugAppCheckProviderFactory
import com.google.firebase.appcheck.playintegrity.PlayIntegrityAppCheckProviderFactory
import java.util.concurrent.TimeUnit

/**
 * Firebase App Check: proves AI requests come from the real Nova app, so nobody can copy the public Firebase key
 * and use up the Gemini quota. Play builds use Play Integrity; sideloaded builds use the debug provider (its token
 * is printed to logcat once and can be allowed in Firebase console › App Check › Manage debug tokens).
 * Requests still work without a token until enforcement is switched on in the Firebase console.
 */
object AppCheck {
  private const val TAG = "NovaAppCheck"
  @Volatile private var installed = false

  /** The Play flavor removes SEND_SMS from the manifest (app.config.js blockedPermissions). */
  fun isPlayBuild(ctx: Context): Boolean = try {
    val info = ctx.packageManager.getPackageInfo(ctx.packageName, PackageManager.GET_PERMISSIONS)
    info.requestedPermissions?.contains(Manifest.permission.SEND_SMS) != true
  } catch (e: Exception) {
    false
  }

  private fun install(ctx: Context) {
    if (installed) return
    synchronized(this) {
      if (installed) return
      if (FirebaseApp.getApps(ctx).isEmpty() && FirebaseApp.initializeApp(ctx) == null) return  // no google-services.json
      val factory = if (isPlayBuild(ctx)) PlayIntegrityAppCheckProviderFactory.getInstance()
        else DebugAppCheckProviderFactory.getInstance()
      FirebaseAppCheck.getInstance().installAppCheckProviderFactory(factory)
      installed = true
    }
  }

  /** A current App Check token, or null (no Firebase, offline, or not allowed yet). Call off the main thread. */
  fun token(ctx: Context): String? = try {
    install(ctx)
    if (!installed) null else Tasks.await(FirebaseAppCheck.getInstance().getAppCheckToken(false), 6, TimeUnit.SECONDS).token
  } catch (e: Exception) {
    Log.w(TAG, "no App Check token: ${e.message}")
    null
  }
}
