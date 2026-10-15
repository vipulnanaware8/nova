package expo.modules.novaphone

import android.app.Notification
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification

/** Forwards the phone's notifications to JS (and from there to the PC). */
class NovaNotificationListener : NotificationListenerService() {
  override fun onNotificationPosted(sbn: StatusBarNotification) {
    if (sbn.packageName == packageName) return
    val n = sbn.notification ?: return
    // Skip ongoing (music, navigation, downloads) and group summary notifications
    if (n.flags and Notification.FLAG_ONGOING_EVENT != 0) return
    if (n.flags and Notification.FLAG_GROUP_SUMMARY != 0) return

    val extras = n.extras
    val title = extras.getCharSequence(Notification.EXTRA_TITLE)?.toString().orEmpty()
    val text = (extras.getCharSequence(Notification.EXTRA_BIG_TEXT)
      ?: extras.getCharSequence(Notification.EXTRA_TEXT))?.toString().orEmpty()
    if (title.isBlank() && text.isBlank()) return

    val appName = try {
      val info = packageManager.getApplicationInfo(sbn.packageName, 0)
      packageManager.getApplicationLabel(info).toString()
    } catch (e: Exception) {
      sbn.packageName
    }
    NovaPhoneModule.emitNotification(appName, sbn.packageName, title, text, sbn.postTime)
  }
}
