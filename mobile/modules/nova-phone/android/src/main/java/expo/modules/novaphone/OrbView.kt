package expo.modules.novaphone

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.RadialGradient
import android.graphics.Shader
import android.graphics.SweepGradient
import android.view.View
import kotlin.math.min
import kotlin.math.sin

/** Nova's glowing sphere: breathes while idle, swells with the voice, swirls while thinking. */
class OrbView(context: Context) : View(context) {
  enum class Mode { LISTENING, THINKING, SPEAKING }

  var mode = Mode.LISTENING
  /** Live loudness 0..1 (mic while listening, a gentle pulse while speaking). */
  var level = 0f

  private var shown = 0f
  private val start = System.nanoTime()
  private val paint = Paint(Paint.ANTI_ALIAS_FLAG)
  private val ring = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE }

  override fun onDraw(canvas: Canvas) {
    super.onDraw(canvas)
    val t = (System.nanoTime() - start) / 1e9f
    val target = when (mode) {
      Mode.LISTENING -> level
      Mode.SPEAKING -> 0.35f + 0.25f * sin(t * 9f) * sin(t * 3.3f)
      Mode.THINKING -> 0.15f
    }
    shown += (target - shown) * 0.25f

    val cx = width / 2f
    val cy = height / 2f
    val base = min(width, height) / 2f * 0.62f
    val r = base * (1f + 0.04f * sin(t * 2f) + 0.16f * shown.coerceIn(0f, 1f))

    // outer glow
    paint.shader = RadialGradient(cx, cy, r * 1.6f,
      intArrayOf(Color.argb(140, 139, 92, 246), Color.argb(60, 34, 211, 238), Color.TRANSPARENT),
      floatArrayOf(0.45f, 0.7f, 1f), Shader.TileMode.CLAMP)
    canvas.drawCircle(cx, cy, r * 1.6f, paint)

    // body
    paint.shader = RadialGradient(cx - r * 0.35f, cy - r * 0.4f, r * 1.5f,
      intArrayOf(Color.rgb(221, 214, 254), Color.rgb(139, 92, 246), Color.rgb(49, 46, 129)),
      floatArrayOf(0f, 0.45f, 1f), Shader.TileMode.CLAMP)
    canvas.drawCircle(cx, cy, r, paint)

    // swirl
    val speed = if (mode == Mode.THINKING) 240f else 60f
    canvas.save()
    canvas.rotate((t * speed) % 360f, cx, cy)
    ring.strokeWidth = r * 0.12f
    ring.shader = SweepGradient(cx, cy,
      intArrayOf(Color.TRANSPARENT, Color.argb(200, 34, 211, 238), Color.TRANSPARENT, Color.argb(160, 244, 114, 182), Color.TRANSPARENT),
      null)
    canvas.drawCircle(cx, cy, r * 0.78f, ring)
    canvas.restore()

    // highlight
    paint.shader = RadialGradient(cx - r * 0.3f, cy - r * 0.45f, r * 0.5f,
      intArrayOf(Color.argb(170, 255, 255, 255), Color.TRANSPARENT), null, Shader.TileMode.CLAMP)
    canvas.drawCircle(cx - r * 0.3f, cy - r * 0.45f, r * 0.5f, paint)

    postInvalidateOnAnimation()
  }
}
