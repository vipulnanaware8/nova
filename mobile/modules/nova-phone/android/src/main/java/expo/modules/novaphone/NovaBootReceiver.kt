package expo.modules.novaphone

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/** Starts "Hey Nova" listening again after the phone restarts or Nova is updated. */
class NovaBootReceiver : BroadcastReceiver() {
  override fun onReceive(context: Context, intent: Intent) {
    val action = intent.action ?: return
    if (action != Intent.ACTION_BOOT_COMPLETED && action != Intent.ACTION_MY_PACKAGE_REPLACED) return
    if (WakeSettings.isEnabled(context)) NovaWakeService.start(context)
  }
}
