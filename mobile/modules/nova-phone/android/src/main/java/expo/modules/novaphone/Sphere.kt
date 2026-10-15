package expo.modules.novaphone

import android.annotation.SuppressLint
import android.app.KeyguardManager
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.graphics.PixelFormat
import android.graphics.drawable.GradientDrawable
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.provider.Settings
import android.text.TextUtils
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import android.widget.Button
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView

/**
 * Shows Nova's sphere when "Hey Nova" is heard with the app closed:
 * a floating bubble over other apps while the phone is in use, or a full-screen page
 * (SphereActivity, over the lock screen, turning the screen on) when it was locked or asleep.
 */
object Sphere {
  data class State(
    val mode: OrbView.Mode = OrbView.Mode.LISTENING,
    val caption: String = "Listening…",
    val question: String? = null,
  )

  @Volatile var state = State()
    private set
  @Volatile var level = 0f

  /** Called when the user taps the sphere away / presses back. */
  var onCancel: (() -> Unit)? = null
  private var onAnswer: ((Boolean) -> Unit)? = null

  private val main = Handler(Looper.getMainLooper())
  private var bubble: Bubble? = null
  internal var activity: SphereActivity? = null

  fun show(context: Context) {
    state = State()
    main.post {
      val app = context.applicationContext
      val power = app.getSystemService(PowerManager::class.java)
      val keyguard = app.getSystemService(KeyguardManager::class.java)
      val fullScreen = !power.isInteractive || keyguard.isKeyguardLocked || !Settings.canDrawOverlays(app)
      if (fullScreen) openActivity(app) else showBubble(app)
    }
  }

  fun update(mode: OrbView.Mode, caption: String) {
    state = state.copy(mode = mode, caption = caption)
    main.post { render() }
  }

  fun ask(question: String, answer: (Boolean) -> Unit) {
    onAnswer = answer
    state = state.copy(mode = OrbView.Mode.THINKING, question = question, caption = question)
    main.post { render() }
  }

  /** User pressed Allow / Deny. Allowing from the lock screen first asks to unlock. */
  internal fun answer(ok: Boolean) {
    val cb = onAnswer ?: return
    onAnswer = null
    state = state.copy(question = null, caption = if (ok) "Okay…" else "Cancelled")
    render()
    cb(ok)
  }

  fun hide(delayMs: Long = 0) {
    main.postDelayed({
      onAnswer?.invoke(false)
      onAnswer = null
      bubble?.remove()
      bubble = null
      activity?.finishAndRemoveTask()
      activity = null
    }, delayMs)
  }

  internal fun cancel() {
    onCancel?.invoke()
    hide()
  }

  internal fun render() {
    bubble?.render(state)
    activity?.render(state)
  }

  // --------------------------------------------------------------- activity

  private fun openActivity(context: Context) {
    val intent = Intent(context, SphereActivity::class.java)
      .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_NO_ANIMATION)
    if (Settings.canDrawOverlays(context)) {
      // apps allowed to draw over others may open a page from the background
      context.startActivity(intent)
      return
    }
    // otherwise a full-screen notification opens it (that's what alarm clocks use)
    val nm = context.getSystemService(NotificationManager::class.java)
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
      nm.createNotificationChannel(NotificationChannel(CHANNEL, "Hey Nova", NotificationManager.IMPORTANCE_HIGH))
    }
    val pi = PendingIntent.getActivity(context, 1, intent, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
    val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
      Notification.Builder(context, CHANNEL)
    } else {
      @Suppress("DEPRECATION")
      Notification.Builder(context)
    }
    nm.notify(NOTIFICATION_ID, builder
      .setSmallIcon(context.applicationInfo.icon)
      .setContentTitle("Nova")
      .setContentText("Listening…")
      .setCategory(Notification.CATEGORY_CALL)
      .setFullScreenIntent(pi, true)
      .setContentIntent(pi)
      .setAutoCancel(true)
      .build())
    main.postDelayed({ nm.cancel(NOTIFICATION_ID) }, 30_000)
  }

  internal fun activityClosed(a: SphereActivity) {
    if (activity === a) activity = null
    a.getSystemService(NotificationManager::class.java).cancel(NOTIFICATION_ID)
  }

  // ----------------------------------------------------------------- bubble

  private fun showBubble(context: Context) {
    if (bubble == null) bubble = Bubble(context)
    bubble?.render(state)
  }

  private const val CHANNEL = "nova_sphere"
  private const val NOTIFICATION_ID = 4713

  /** Floating glass card with the orb, a caption and Allow/Deny when needed. */
  private class Bubble(private val context: Context) {
    private val wm = context.getSystemService(WindowManager::class.java)
    private val orb = OrbView(context)
    private val caption = TextView(context)
    private val buttons = LinearLayout(context)
    private val root = FrameLayout(context)

    init {
      val card = LinearLayout(context).apply {
        orientation = LinearLayout.VERTICAL
        gravity = Gravity.CENTER_HORIZONTAL
        setPadding(dp(16), dp(10), dp(16), dp(14))
        background = GradientDrawable().apply {
          cornerRadius = dp(28).toFloat()
          colors = intArrayOf(Color.argb(235, 24, 22, 48), Color.argb(235, 40, 28, 78))
          orientation = GradientDrawable.Orientation.TL_BR
          setStroke(dp(1), Color.argb(70, 255, 255, 255))
        }
        elevation = dp(12).toFloat()
      }
      card.addView(orb, LinearLayout.LayoutParams(dp(96), dp(96)))
      caption.apply {
        setTextColor(Color.WHITE)
        setTextSize(TypedValue.COMPLEX_UNIT_SP, 16f)
        gravity = Gravity.CENTER
        maxLines = 4
        ellipsize = TextUtils.TruncateAt.END
      }
      card.addView(caption, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT))
      buttons.orientation = LinearLayout.HORIZONTAL
      buttons.gravity = Gravity.CENTER
      buttons.addView(pill("Deny", false), LinearLayout.LayoutParams(0, dp(44), 1f).apply { setMargins(0, dp(10), dp(6), 0) })
      buttons.addView(pill("Allow", true), LinearLayout.LayoutParams(0, dp(44), 1f).apply { setMargins(dp(6), dp(10), 0, 0) })
      card.addView(buttons, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT))
      orb.setOnClickListener { Sphere.cancel() }
      root.addView(card, FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.WRAP_CONTENT))
      root.setPadding(dp(16), 0, dp(16), dp(32))

      @Suppress("DEPRECATION")
      val type = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY
      else WindowManager.LayoutParams.TYPE_PHONE
      val lp = WindowManager.LayoutParams(
        WindowManager.LayoutParams.MATCH_PARENT, WindowManager.LayoutParams.WRAP_CONTENT, type,
        WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
        PixelFormat.TRANSLUCENT,
      ).apply { gravity = Gravity.BOTTOM }
      root.alpha = 0f
      root.translationY = dp(40).toFloat()
      wm.addView(root, lp)
      root.animate().alpha(1f).translationY(0f).setDuration(220).start()
      tick()
    }

    private fun tick() {
      orb.level = Sphere.level
      if (root.isAttachedToWindow) root.postDelayed({ tick() }, 50)
    }

    @SuppressLint("SetTextI18n")
    fun render(s: State) {
      orb.mode = s.mode
      caption.text = s.caption
      buttons.visibility = if (s.question != null) View.VISIBLE else View.GONE
    }

    fun remove() {
      root.animate().alpha(0f).translationY(dp(40).toFloat()).setDuration(180).withEndAction {
        try {
          wm.removeView(root)
        } catch (e: Exception) {
          // already gone
        }
      }.start()
    }

    private fun pill(label: String, ok: Boolean) = Button(context).apply {
      text = label
      isAllCaps = false
      setTextColor(Color.WHITE)
      background = GradientDrawable().apply {
        cornerRadius = dp(22).toFloat()
        setColor(if (ok) Color.rgb(124, 58, 237) else Color.argb(60, 255, 255, 255))
      }
      setOnClickListener { Sphere.answer(ok) }
    }

    private fun dp(v: Int) = (v * context.resources.displayMetrics.density).toInt()
  }
}
