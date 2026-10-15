package expo.modules.novaphone

import android.app.Activity
import android.app.KeyguardManager
import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.os.Build
import android.os.Bundle
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView

/** Full-screen sphere, shown over the lock screen (turns the screen on) when "Hey Nova" wakes the phone. */
class SphereActivity : Activity() {
  private lateinit var orb: OrbView
  private lateinit var caption: TextView
  private lateinit var buttons: LinearLayout

  override fun onCreate(savedInstanceState: Bundle?) {
    super.onCreate(savedInstanceState)
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O_MR1) {
      setShowWhenLocked(true)
      setTurnScreenOn(true)
    } else {
      @Suppress("DEPRECATION")
      window.addFlags(WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED or WindowManager.LayoutParams.FLAG_TURN_SCREEN_ON)
    }
    window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)

    val root = LinearLayout(this).apply {
      orientation = LinearLayout.VERTICAL
      gravity = Gravity.CENTER
      setPadding(dp(28), dp(48), dp(28), dp(48))
      background = GradientDrawable(
        GradientDrawable.Orientation.TL_BR,
        intArrayOf(Color.rgb(12, 10, 32), Color.rgb(36, 22, 74), Color.rgb(10, 32, 52)),
      )
    }
    orb = OrbView(this)
    orb.setOnClickListener { Sphere.cancel() }
    root.addView(orb, LinearLayout.LayoutParams(dp(260), dp(260)))
    caption = TextView(this).apply {
      setTextColor(Color.WHITE)
      setTextSize(TypedValue.COMPLEX_UNIT_SP, 22f)
      gravity = Gravity.CENTER
      setPadding(0, dp(24), 0, 0)
    }
    root.addView(caption, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT))
    buttons = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
    buttons.addView(pill("Deny", false), LinearLayout.LayoutParams(0, dp(52), 1f).apply { setMargins(0, dp(28), dp(8), 0) })
    buttons.addView(pill("Allow", true), LinearLayout.LayoutParams(0, dp(52), 1f).apply { setMargins(dp(8), dp(28), 0, 0) })
    root.addView(buttons, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT))
    val hint = TextView(this).apply {
      text = "Tap the sphere to stop"
      setTextColor(Color.argb(140, 255, 255, 255))
      setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
      gravity = Gravity.CENTER
      setPadding(0, dp(36), 0, 0)
    }
    root.addView(hint)
    setContentView(root)

    Sphere.activity = this
    tick()
    render(Sphere.state)
  }

  private fun tick() {
    orb.level = Sphere.level
    if (!isFinishing) orb.postDelayed({ tick() }, 50)
  }

  fun render(s: Sphere.State) {
    orb.mode = s.mode
    caption.text = s.caption
    buttons.visibility = if (s.question != null) View.VISIBLE else View.GONE
  }

  @Deprecated("Back closes the sphere")
  override fun onBackPressed() {
    Sphere.cancel()
  }

  override fun onDestroy() {
    Sphere.activityClosed(this)
    super.onDestroy()
  }

  private fun pill(label: String, ok: Boolean) = Button(this).apply {
    text = label
    isAllCaps = false
    setTextColor(Color.WHITE)
    setTextSize(TypedValue.COMPLEX_UNIT_SP, 17f)
    background = GradientDrawable().apply {
      cornerRadius = dp(26).toFloat()
      setColor(if (ok) Color.rgb(124, 58, 237) else Color.argb(60, 255, 255, 255))
    }
    setOnClickListener {
      val keyguard = getSystemService(KeyguardManager::class.java)
      if (ok && keyguard.isKeyguardLocked && Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
        // risky actions need the owner: unlock first
        keyguard.requestDismissKeyguard(this@SphereActivity, object : KeyguardManager.KeyguardDismissCallback() {
          override fun onDismissSucceeded() = Sphere.answer(true)
          override fun onDismissCancelled() = Sphere.answer(false)
          override fun onDismissError() = Sphere.answer(false)
        })
      } else {
        Sphere.answer(ok)
      }
    }
  }

  private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()
}
