package com.animetracker.mobile

import android.app.Activity
import android.app.Dialog
import android.content.Context
import android.content.res.ColorStateList
import android.graphics.Bitmap
import android.graphics.BitmapShader
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.ColorFilter
import android.graphics.DashPathEffect
import android.graphics.Outline
import android.graphics.Paint
import android.graphics.Path
import android.graphics.PixelFormat
import android.graphics.RadialGradient
import android.graphics.Rect
import android.graphics.RectF
import android.graphics.Shader
import android.graphics.Typeface
import android.graphics.drawable.ColorDrawable
import android.graphics.drawable.Drawable
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.RippleDrawable
import android.graphics.drawable.StateListDrawable
import android.text.Editable
import android.text.SpannableString
import android.text.Spanned
import android.text.TextWatcher
import android.text.style.ForegroundColorSpan
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.ViewOutlineProvider
import android.view.Window
import android.view.WindowManager
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.core.content.ContextCompat
import androidx.core.content.res.ResourcesCompat
import kotlin.math.ceil
import kotlin.math.roundToInt

/** Editorial theme tokens shared with the desktop frontend (frontend/src/index.css). */
object Palette {
    val PAPER = Color.parseColor("#F4EFE3")
    val PAPER_50 = Color.parseColor("#FCF9F1")
    val PAPER_100 = Color.parseColor("#F4EFE3")
    val PAPER_200 = Color.parseColor("#EBE1CD")
    val PAPER_300 = Color.parseColor("#DFD2B8")
    val PAPER_400 = Color.parseColor("#CDBB98")

    val INK = Color.parseColor("#17130D")
    val INK_950 = Color.parseColor("#110E09")
    val INK_800 = Color.parseColor("#241E15")
    val INK_700 = Color.parseColor("#362E21")
    val INK_600 = Color.parseColor("#544A39")
    val INK_500 = Color.parseColor("#746856")
    val INK_400 = Color.parseColor("#978A75")
    val INK_300 = Color.parseColor("#BCB09C")

    val BRAND_50 = Color.parseColor("#FEF5F1")
    val BRAND_100 = Color.parseColor("#FCE6DC")
    val BRAND_200 = Color.parseColor("#F8CAB9")
    val BRAND_300 = Color.parseColor("#F0A28C")
    val BRAND_400 = Color.parseColor("#E47157")
    val BRAND_500 = Color.parseColor("#CF452B")
    val BRAND_600 = Color.parseColor("#B3341E")
    val BRAND_700 = Color.parseColor("#932917")
    val BRAND_800 = Color.parseColor("#762314")

    val NIGHT = Color.parseColor("#15110B")
    val NIGHT_50 = Color.parseColor("#FCF9F1")
    val NIGHT_100 = Color.parseColor("#F4EFE3")
    val NIGHT_200 = Color.parseColor("#EBE1CD")
    val NIGHT_300 = Color.parseColor("#DFD2B8")

    val EMERALD = Color.parseColor("#059669")
    val EMERALD_DARK = Color.parseColor("#047857")
    val EMERALD_DEEP = Color.parseColor("#065F46")
    val AMBER = Color.parseColor("#F59E0B")
    val AMBER_DARK = Color.parseColor("#B45309")
    val AMBER_DEEP = Color.parseColor("#78350F")
    val SKY = Color.parseColor("#0EA5E9")
    val SKY_DARK = Color.parseColor("#0369A1")
    val INDIGO = Color.parseColor("#4F46E5")
    val INDIGO_DEEP = Color.parseColor("#312E81")
    val ROSE = Color.parseColor("#E11D48")
    val ROSE_DARK = Color.parseColor("#BE123C")
    val ROSE_DEEP = Color.parseColor("#9F1239")
    val ORANGE_DARK = Color.parseColor("#9A3412")

    fun alpha(color: Int, alpha: Float): Int {
        val a = (alpha.coerceIn(0f, 1f) * 255f).roundToInt()
        return Color.argb(a, Color.red(color), Color.green(color), Color.blue(color))
    }

    /** Mix [fg] into [bg] by [ratio] (0 = bg, 1 = fg). */
    fun blend(fg: Int, bg: Int, ratio: Float): Int {
        val r = ratio.coerceIn(0f, 1f)
        return Color.rgb(
            (Color.red(bg) + (Color.red(fg) - Color.red(bg)) * r).roundToInt(),
            (Color.green(bg) + (Color.green(fg) - Color.green(bg)) * r).roundToInt(),
            (Color.blue(bg) + (Color.blue(fg) - Color.blue(bg)) * r).roundToInt(),
        )
    }
}

/** Rounded box with a hard offset shadow (the desktop's `shadow-card` / `shadow-ink` look). */
class BoxDrawable(
    var fillColor: Int,
    var cornerRadius: Float,
    var strokeWidth: Float = 0f,
    var strokeColor: Int = Color.TRANSPARENT,
    var shadowSize: Float = 0f,
    var shadowColor: Int = Palette.alpha(Palette.INK, 0.12f),
    var accentColor: Int = Color.TRANSPARENT,
    var accentWidth: Float = 0f,
    var dashed: Boolean = false,
) : Drawable() {
    private val fillPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val strokePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE }
    private val shadowPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val accentPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private var dashEffect: DashPathEffect? = null

    override fun draw(canvas: Canvas) {
        val b = bounds
        val w = b.width().toFloat()
        val h = b.height().toFloat()
        if (w <= 0f || h <= 0f) return
        val s = shadowSize.coerceAtMost(minOf(w, h) / 2f)
        val bw = (w - s).coerceAtLeast(1f)
        val bh = (h - s).coerceAtLeast(1f)
        val radius = cornerRadius.coerceAtMost(minOf(bw, bh) / 2f)

        if (s > 0f && Color.alpha(shadowColor) > 0) {
            shadowPaint.color = shadowColor
            canvas.drawRoundRect(s, s, w, h, radius, radius, shadowPaint)
        }

        val body = RectF(0f, 0f, bw, bh)
        fillPaint.color = fillColor
        canvas.drawRoundRect(body, radius, radius, fillPaint)

        if (accentWidth > 0f && Color.alpha(accentColor) > 0) {
            val save = canvas.save()
            val clip = Path().apply { addRoundRect(body, radius, radius, Path.Direction.CW) }
            canvas.clipPath(clip)
            accentPaint.color = accentColor
            canvas.drawRect(0f, 0f, accentWidth, bh, accentPaint)
            canvas.restoreToCount(save)
        }

        if (strokeWidth > 0f && Color.alpha(strokeColor) > 0) {
            strokePaint.strokeWidth = strokeWidth
            strokePaint.color = strokeColor
            strokePaint.pathEffect = if (dashed) {
                if (dashEffect == null) dashEffect = DashPathEffect(floatArrayOf(strokeWidth * 3.2f, strokeWidth * 2.6f), 0f)
                dashEffect
            } else {
                null
            }
            val inset = strokeWidth / 2f
            val r = (radius - inset).coerceAtLeast(0f)
            canvas.drawRoundRect(inset, inset, bw - inset, bh - inset, r, r, strokePaint)
        }
    }

    override fun getPadding(padding: Rect): Boolean {
        if (shadowSize > 0f) {
            val s = ceil(shadowSize.toDouble()).toInt()
            padding.set(0, 0, s, s)
            return true
        }
        padding.set(0, 0, 0, 0)
        return false
    }

    override fun setAlpha(alpha: Int) {
        fillPaint.alpha = alpha
        strokePaint.alpha = alpha
        shadowPaint.alpha = alpha
        accentPaint.alpha = alpha
        invalidateSelf()
    }

    override fun setColorFilter(colorFilter: ColorFilter?) {
        fillPaint.colorFilter = colorFilter
        strokePaint.colorFilter = colorFilter
        shadowPaint.colorFilter = colorFilter
        accentPaint.colorFilter = colorFilter
        invalidateSelf()
    }

    @Deprecated("Deprecated in Java")
    override fun getOpacity(): Int = PixelFormat.TRANSLUCENT
}

/** Warm paper canvas with the desktop's dot grid and soft brand/indigo glows. */
class PaperDrawable(context: Context) : Drawable() {
    private val density = context.resources.displayMetrics.density
    private val paperPaint = Paint().apply { color = Palette.PAPER }
    private val dotPaint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val glowPaint = Paint(Paint.ANTI_ALIAS_FLAG)
    private var glowKey = ""
    private val dotTile: Bitmap

    init {
        val tile = (18f * density).roundToInt().coerceAtLeast(4)
        val bmp = Bitmap.createBitmap(tile, tile, Bitmap.Config.ARGB_8888)
        val c = Canvas(bmp)
        val p = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = Palette.alpha(Palette.INK, 0.075f)
        }
        val radius = 1f * density
        c.drawCircle(1.5f * density, 1.5f * density, radius, p)
        c.drawCircle(tile + 1.5f * density, 1.5f * density, radius, p)
        dotTile = bmp
        dotPaint.shader = BitmapShader(dotTile, Shader.TileMode.REPEAT, Shader.TileMode.REPEAT)
    }

    override fun draw(canvas: Canvas) {
        val b = bounds
        if (b.width() <= 0 || b.height() <= 0) return
        canvas.drawRect(b, paperPaint)

        val key = "${b.width()}x${b.height()}"
        if (key != glowKey) {
            glowKey = key
            val w = b.width().toFloat()
            val h = b.height().toFloat()
            glowPaint.shader = RadialGradient(
                b.left + w * 0.92f,
                b.top - h * 0.02f,
                w * 0.85f,
                intArrayOf(Palette.alpha(Palette.BRAND_500, 0.085f), Color.TRANSPARENT),
                floatArrayOf(0f, 1f),
                Shader.TileMode.CLAMP,
            )
        }
        canvas.drawRect(b, glowPaint)
        canvas.drawRect(b, dotPaint)
    }

    override fun setAlpha(alpha: Int) = Unit
    override fun setColorFilter(colorFilter: ColorFilter?) = Unit

    @Deprecated("Deprecated in Java")
    override fun getOpacity(): Int = PixelFormat.OPAQUE
}

/** Wax-seal brand mark matching the desktop sidebar/top bar seal. */
class SealView(
    context: Context,
    private val sizeDp: Int = 40,
    private val iconOnlyColor: Int? = null,
) : View(context) {
    private val density = resources.displayMetrics.density
    private val fillPaint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val strokePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE }

    init {
        layoutParams = ViewGroup.LayoutParams(dp(sizeDp), dp(sizeDp))
    }

    private fun dp(v: Number): Int = (v.toFloat() * density + 0.5f).toInt()

    override fun onDraw(canvas: Canvas) {
        val total = sizeDp * density
        val shadow = 2f * density
        val margin = 1f * density
        val side = total - margin * 2f - shadow
        val left = margin
        val top = margin
        val right = left + side
        val bottom = top + side
        val radius = side * 0.22f

        canvas.save()
        canvas.rotate(-2.2f, total / 2f, total / 2f)

        fillPaint.color = if (iconOnlyColor != null) iconOnlyColor else Palette.alpha(Palette.INK, 0.85f)
        canvas.drawRoundRect(left + shadow, top + shadow, right + shadow, bottom + shadow, radius, radius, fillPaint)

        fillPaint.color = if (iconOnlyColor != null) iconOnlyColor else Palette.BRAND_500
        canvas.drawRoundRect(left, top, right, bottom, radius, radius, fillPaint)

        strokePaint.strokeWidth = 2f * density
        strokePaint.color = if (iconOnlyColor != null) Palette.alpha(Palette.PAPER_50, 0.35f) else Palette.BRAND_700
        canvas.drawRoundRect(left, top, right, bottom, radius, radius, strokePaint)

        val ringInset = 3.5f * density
        strokePaint.strokeWidth = 1f * density
        strokePaint.color = if (iconOnlyColor != null) Palette.PAPER_50 else Palette.alpha(Palette.PAPER_50, 0.38f)
        canvas.drawRoundRect(
            left + ringInset,
            top + ringInset,
            right - ringInset,
            bottom - ringInset,
            (radius - ringInset).coerceAtLeast(1f),
            (radius - ringInset).coerceAtLeast(1f),
            strokePaint,
        )

        fillPaint.color = Palette.PAPER_50
        val cx = total / 2f - 0.6f * density
        val cy = total / 2f + 0.8f * density
        val r = side * 0.23f
        drawSparkle(canvas, cx, cy, r, fillPaint)
        drawSparkle(canvas, cx + r * 1.18f, cy - r * 1.12f, r * 0.42f, fillPaint)
        canvas.restore()
    }

    private fun drawSparkle(canvas: Canvas, cx: Float, cy: Float, r: Float, paint: Paint) {
        val inner = r * 0.24f
        val path = Path().apply {
            moveTo(cx, cy - r)
            quadTo(cx + inner, cy - inner, cx + r, cy)
            quadTo(cx + inner, cy + inner, cx, cy + r)
            quadTo(cx - inner, cy + inner, cx - r, cy)
            quadTo(cx - inner, cy - inner, cx, cy - r)
            close()
        }
        canvas.drawPath(path, paint)
    }
}

/** Simple wrapping row for chips. */
class FlowLayout @JvmOverloads constructor(
    context: Context,
    attrs: android.util.AttributeSet? = null,
) : ViewGroup(context, attrs) {
    var hSpacing: Int = 0
    var vSpacing: Int = 0

    override fun generateDefaultLayoutParams(): ViewGroup.LayoutParams {
        return ViewGroup.LayoutParams(
            ViewGroup.LayoutParams.WRAP_CONTENT,
            ViewGroup.LayoutParams.WRAP_CONTENT,
        )
    }

    override fun generateLayoutParams(attrs: android.util.AttributeSet?): ViewGroup.LayoutParams {
        return ViewGroup.LayoutParams(
            ViewGroup.LayoutParams.WRAP_CONTENT,
            ViewGroup.LayoutParams.WRAP_CONTENT,
        )
    }

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        val widthMode = MeasureSpec.getMode(widthMeasureSpec)
        val widthSize = MeasureSpec.getSize(widthMeasureSpec)
        val maxWidth = if (widthMode == MeasureSpec.UNSPECIFIED) Int.MAX_VALUE else widthSize
        var x = 0
        var y = 0
        var rowHeight = 0
        var widest = 0
        var visible = 0
        for (i in 0 until childCount) {
            val child = getChildAt(i)
            if (child.visibility == GONE) continue
            visible++
            measureChild(child, MeasureSpec.makeMeasureSpec(maxWidth, MeasureSpec.AT_MOST), heightMeasureSpec)
            val cw = child.measuredWidth
            val ch = child.measuredHeight
            if (x > 0 && x + cw > maxWidth) {
                x = 0
                y += rowHeight + vSpacing
                rowHeight = 0
            }
            x += cw
            rowHeight = maxOf(rowHeight, ch)
            widest = maxOf(widest, x)
            x += hSpacing
        }
        val totalHeight = if (visible == 0) 0 else y + rowHeight
        setMeasuredDimension(if (widthMode == MeasureSpec.EXACTLY) widthSize else widest, totalHeight)
    }

    override fun onLayout(changed: Boolean, l: Int, t: Int, r: Int, b: Int) {
        val maxWidth = r - l
        var x = 0
        var y = 0
        var rowHeight = 0
        for (i in 0 until childCount) {
            val child = getChildAt(i)
            if (child.visibility == GONE) continue
            val cw = child.measuredWidth
            val ch = child.measuredHeight
            if (x > 0 && x + cw > maxWidth) {
                x = 0
                y += rowHeight + vSpacing
                rowHeight = 0
            }
            child.layout(x, y, x + cw, y + ch)
            x += cw + hSpacing
            rowHeight = maxOf(rowHeight, ch)
        }
    }
}

/** Thin progress bar (status cards). */
class ProgressLineView(context: Context) : View(context) {
    private val density = resources.displayMetrics.density
    private val trackPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Palette.PAPER_200 }
    private val borderPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = 1f * density
        color = Palette.alpha(Palette.INK, 0.15f)
    }
    private val fillPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Palette.BRAND_500 }
    var fraction: Float = 0f
        set(value) {
            field = value.coerceIn(0f, 1f)
            invalidate()
        }
    var barColor: Int = Palette.BRAND_500
        set(value) {
            field = value
            fillPaint.color = value
            invalidate()
        }

    override fun onDraw(canvas: Canvas) {
        val w = width.toFloat()
        val h = height.toFloat()
        val r = h / 2f
        canvas.drawRoundRect(0f, 0f, w, h, r, r, trackPaint)
        if (fraction > 0f) {
            val save = canvas.save()
            val clip = Path().apply { addRoundRect(0f, 0f, w, h, r, r, Path.Direction.CW) }
            canvas.clipPath(clip)
            canvas.drawRect(0f, 0f, w * fraction, h, fillPaint)
            canvas.restoreToCount(save)
        }
        val inset = borderPaint.strokeWidth / 2f
        canvas.drawRoundRect(inset, inset, w - inset, h - inset, (r - inset).coerceAtLeast(0f), (r - inset).coerceAtLeast(0f), borderPaint)
    }
}

/** Search field with a leading search icon, focus ring and clear button. */
class TrackerSearchField(
    context: Context,
    private val ui: Ui,
    hint: String,
    onChange: (String) -> Unit,
) : FrameLayout(context) {
    val edit: EditText
    private val clearButton: ImageView

    init {
        layoutParams = LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            ui.dp(44),
        )
        background = StateListDrawable().apply {
            addState(
                intArrayOf(android.R.attr.state_focused),
                BoxDrawable(
                    fillColor = Color.WHITE,
                    cornerRadius = ui.dpf(12f),
                    strokeWidth = ui.dpf(1.5f),
                    strokeColor = Palette.BRAND_600,
                ),
            )
            addState(
                intArrayOf(),
                BoxDrawable(
                    fillColor = Palette.PAPER_50,
                    cornerRadius = ui.dpf(12f),
                    strokeWidth = ui.dpf(1.5f),
                    strokeColor = Palette.alpha(Palette.INK, 0.25f),
                ),
            )
        }
        val searchIcon = ImageView(context).apply {
            setImageResource(R.drawable.ic_search)
            setColorFilter(Palette.INK_500)
            layoutParams = LayoutParams(ui.dp(17), ui.dp(17), Gravity.START or Gravity.CENTER_VERTICAL).apply {
                leftMargin = ui.dp(13)
            }
            importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
        }
        edit = EditText(context).apply {
            this.hint = hint
            textSize = 13.5f
            setTypeface(ui.sans)
            setTextColor(Palette.INK)
            setHintTextColor(Palette.alpha(Palette.INK_500, 0.7f))
            background = null
            isSingleLine = true
            includeFontPadding = false
            gravity = Gravity.CENTER_VERTICAL
            setPadding(ui.dp(39), 0, ui.dp(40), 0)
            inputType = android.text.InputType.TYPE_CLASS_TEXT
            imeOptions = android.view.inputmethod.EditorInfo.IME_ACTION_SEARCH
            layoutParams = LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
        }
        clearButton = ImageView(context).apply {
            setImageResource(R.drawable.ic_close)
            setColorFilter(Palette.INK_500)
            visibility = View.GONE
            scaleType = ImageView.ScaleType.CENTER
            layoutParams = LayoutParams(ui.dp(34), ui.dp(34), Gravity.END or Gravity.CENTER_VERTICAL).apply {
                rightMargin = ui.dp(5)
            }
            setOnClickListener {
                edit.setText("")
                edit.requestFocus()
            }
            contentDescription = "Clear search"
        }
        addView(searchIcon)
        addView(edit)
        addView(clearButton)
        edit.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) = Unit
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) = Unit
            override fun afterTextChanged(s: Editable?) {
                clearButton.visibility = if (s.isNullOrEmpty()) View.GONE else View.VISIBLE
                onChange(s?.toString().orEmpty())
            }
        })
    }
}

class Ui(val context: Context) {
    val density: Float = context.resources.displayMetrics.density

    val display: Typeface =
        ResourcesCompat.getFont(context, R.font.bricolage_extra_bold) ?: Typeface.DEFAULT_BOLD
    val displayBold: Typeface =
        ResourcesCompat.getFont(context, R.font.bricolage_bold) ?: Typeface.DEFAULT_BOLD
    val sans: Typeface =
        ResourcesCompat.getFont(context, R.font.dm_sans_regular) ?: Typeface.DEFAULT
    val sansMedium: Typeface =
        ResourcesCompat.getFont(context, R.font.dm_sans_medium) ?: Typeface.DEFAULT
    val sansSemibold: Typeface =
        ResourcesCompat.getFont(context, R.font.dm_sans_semibold) ?: Typeface.DEFAULT_BOLD
    val sansBold: Typeface =
        ResourcesCompat.getFont(context, R.font.dm_sans_bold) ?: Typeface.DEFAULT_BOLD
    val monoMedium: Typeface =
        ResourcesCompat.getFont(context, R.font.jetbrains_mono_medium) ?: Typeface.MONOSPACE
    val monoSemibold: Typeface =
        ResourcesCompat.getFont(context, R.font.jetbrains_mono_semibold) ?: Typeface.MONOSPACE

    fun dp(value: Int): Int = (value * density + 0.5f).toInt()
    fun dp(value: Float): Int = (value * density + 0.5f).toInt()
    fun dpf(value: Float): Float = value * density

    fun text(
        value: CharSequence,
        sizeSp: Float,
        typeface: Typeface,
        color: Int,
        letterSpacingEm: Float? = null,
        lineHeightMul: Float = 1f,
    ): TextView {
        return TextView(context).apply {
            text = value
            textSize = sizeSp
            setTypeface(typeface)
            setTextColor(color)
            includeFontPadding = false
            if (letterSpacingEm != null) letterSpacing = letterSpacingEm
            if (lineHeightMul != 1f) setLineSpacing(0f, lineHeightMul)
        }
    }

    fun eyebrow(value: String): TextView {
        return text(value.uppercase(), 10f, monoSemibold, Palette.BRAND_700, 0.18f)
    }

    fun displayTitle(value: String, sizeSp: Float = 32f): TextView {
        return text(value, sizeSp, display, Palette.INK, -0.025f, 0.98f)
    }

    fun heading(value: String, sizeSp: Float = 20f): TextView {
        return text(value, sizeSp, display, Palette.INK, -0.02f, 1f)
    }

    fun cardTitle(value: String, sizeSp: Float = 16f): TextView {
        return text(value, sizeSp, displayBold, Palette.INK, -0.015f, 1.05f)
    }

    fun body(value: CharSequence, sizeSp: Float = 13f, color: Int = Palette.INK_600): TextView {
        return text(value, sizeSp, sans, color, null, 1.35f)
    }

    fun mono(value: CharSequence, sizeSp: Float = 10f, color: Int = Palette.INK_500, semibold: Boolean = false): TextView {
        return text(value, sizeSp, if (semibold) monoSemibold else monoMedium, color, null, 1.2f)
    }

    fun fieldLabel(value: String): TextView {
        return text(value.uppercase(), 9.5f, monoSemibold, Palette.INK_600, 0.12f).apply {
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = dp(6) }
        }
    }

    fun field(
        hint: String,
        value: String = "",
        inputType: Int = android.text.InputType.TYPE_CLASS_TEXT,
        imeOptions: Int = android.view.inputmethod.EditorInfo.IME_ACTION_NEXT,
    ): EditText {
        val normal = BoxDrawable(
            fillColor = Palette.PAPER_50,
            cornerRadius = dpf(12f),
            strokeWidth = dpf(1.5f),
            strokeColor = Palette.alpha(Palette.INK, 0.25f),
        )
        val focused = BoxDrawable(
            fillColor = Color.WHITE,
            cornerRadius = dpf(12f),
            strokeWidth = dpf(1.5f),
            strokeColor = Palette.BRAND_600,
        )
        val bg = StateListDrawable().apply {
            addState(intArrayOf(android.R.attr.state_focused), focused)
            addState(intArrayOf(), normal)
        }
        return EditText(context).apply {
            this.hint = hint
            if (value.isNotEmpty()) setText(value)
            this.inputType = inputType
            this.imeOptions = imeOptions
            textSize = 14f
            setTypeface(sans)
            setTextColor(Palette.INK)
            setHintTextColor(Palette.alpha(Palette.INK_500, 0.7f))
            background = bg
            isSingleLine = true
            includeFontPadding = false
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(14), 0, dp(14), 0)
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                dp(46),
            )
        }
    }

    fun box(
        fill: Int,
        radiusDp: Float,
        strokeDp: Float = 1.5f,
        strokeColor: Int = Palette.alpha(Palette.INK, 0.2f),
        shadowDp: Float = 0f,
        shadowColor: Int = Palette.alpha(Palette.INK, 0.12f),
        accentColor: Int = Color.TRANSPARENT,
        accentWidthDp: Float = 0f,
        dashed: Boolean = false,
    ): BoxDrawable {
        return BoxDrawable(
            fillColor = fill,
            cornerRadius = dpf(radiusDp),
            strokeWidth = if (strokeDp > 0f) dpf(strokeDp) else 0f,
            strokeColor = strokeColor,
            shadowSize = dpf(shadowDp),
            shadowColor = shadowColor,
            accentColor = accentColor,
            accentWidth = dpf(accentWidthDp),
            dashed = dashed,
        )
    }

    fun pressable(content: Drawable, rippleColor: Int = Palette.alpha(Palette.INK, 0.1f)): Drawable {
        return RippleDrawable(ColorStateList.valueOf(rippleColor), content, null)
    }

    fun setBox(
        view: View,
        fill: Int,
        radiusDp: Float,
        strokeDp: Float = 1.5f,
        strokeColor: Int = Palette.alpha(Palette.INK, 0.2f),
        shadowDp: Float = 0f,
        shadowColor: Int = Palette.alpha(Palette.INK, 0.12f),
        accentColor: Int = Color.TRANSPARENT,
        accentWidthDp: Float = 0f,
        dashed: Boolean = false,
        pressable: Boolean = false,
        rippleColor: Int = Palette.alpha(Palette.INK, 0.1f),
    ): BoxDrawable {
        val box = box(fill, radiusDp, strokeDp, strokeColor, shadowDp, shadowColor, accentColor, accentWidthDp, dashed)
        view.background = if (pressable) pressable(box, rippleColor) else box
        return box
    }

    fun icon(res: Int, tint: Int, sizeDp: Int): Drawable {
        val d = ContextCompat.getDrawable(context, res)!!.mutate()
        d.setTint(tint)
        return SizedDrawable(d, dp(sizeDp))
    }

    enum class ButtonKind { PRIMARY, GHOST, GHOST_DANGER, INK, SOFT, DANGER }

    fun button(
        label: String,
        kind: ButtonKind = ButtonKind.PRIMARY,
        iconRes: Int? = null,
        heightDp: Int = 40,
        textSize: Float = 12.5f,
        horizontalPadDp: Int = 14,
        onClick: () -> Unit,
    ): TextView {
        val shadow = 2
        val spec = when (kind) {
            ButtonKind.PRIMARY -> ButtonSpec(
                fill = Palette.BRAND_500,
                border = Palette.INK,
                fg = Palette.PAPER_50,
                shadowColor = Palette.INK,
                ripple = Palette.alpha(Palette.PAPER_50, 0.22f),
            )
            ButtonKind.GHOST -> ButtonSpec(
                fill = Palette.PAPER_50,
                border = Palette.alpha(Palette.INK, 0.7f),
                fg = Palette.INK,
                shadowColor = Palette.alpha(Palette.INK, 0.22f),
                ripple = Palette.alpha(Palette.INK, 0.08f),
            )
            ButtonKind.INK -> ButtonSpec(
                fill = Palette.INK,
                border = Palette.INK,
                fg = Palette.PAPER_50,
                shadowColor = Palette.alpha(Palette.INK, 0.35f),
                ripple = Palette.alpha(Palette.PAPER_50, 0.16f),
            )
            ButtonKind.SOFT -> ButtonSpec(
                fill = Palette.BRAND_100,
                border = Palette.alpha(Palette.BRAND_600, 0.6f),
                fg = Palette.BRAND_800,
                shadowColor = Palette.alpha(Palette.BRAND_500, 0.28f),
                ripple = Palette.alpha(Palette.BRAND_500, 0.12f),
            )
            ButtonKind.GHOST_DANGER -> ButtonSpec(
                fill = Palette.PAPER_50,
                border = Palette.alpha(Palette.ROSE_DARK, 0.45f),
                fg = Palette.ROSE_DARK,
                shadowColor = Palette.alpha(Palette.INK, 0.12f),
                ripple = Palette.alpha(Palette.ROSE_DARK, 0.08f),
            )
            ButtonKind.DANGER -> ButtonSpec(
                fill = Palette.ROSE_DARK,
                border = Palette.INK,
                fg = Palette.PAPER_50,
                shadowColor = Palette.INK,
                ripple = Palette.alpha(Palette.PAPER_50, 0.2f),
            )
        }
        val fill = spec.fill
        val strokeColor = spec.border
        val fg = spec.fg
        val shadowColor = spec.shadowColor
        val ripple = spec.ripple
        return TextView(context).apply {
            text = label
            this.textSize = textSize
            setTypeface(sansBold)
            setTextColor(fg)
            gravity = Gravity.CENTER
            includeFontPadding = false
            isSingleLine = true
            isAllCaps = false
            minWidth = 0
            minHeight = 0
            maxLines = 1
            ellipsize = android.text.TextUtils.TruncateAt.END
            val box = box(
                fill = fill,
                radiusDp = 10f,
                strokeDp = 1.5f,
                strokeColor = strokeColor,
                shadowDp = shadow.toFloat(),
                shadowColor = shadowColor,
            )
            background = pressable(box, ripple)
            setPadding(dp(horizontalPadDp), 0, dp(horizontalPadDp + shadow), dp(shadow))
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                dp(heightDp + shadow),
            )
            if (iconRes != null) {
                val icon = icon(iconRes, fg, 15)
                setCompoundDrawables(icon, null, null, null)
                compoundDrawablePadding = dp(6)
            }
            stateListAnimator = null
            isClickable = true
            isFocusable = true
            setOnClickListener { onClick() }
        }
    }

    private data class ButtonSpec(
        val fill: Int,
        val border: Int,
        val fg: Int,
        val shadowColor: Int,
        val ripple: Int,
    )

    fun iconButton(
        iconRes: Int,
        description: String,
        tint: Int = Palette.INK,
        kind: ButtonKind = ButtonKind.GHOST,
        sizeDp: Int = 38,
        onClick: () -> Unit,
    ): ImageView {
        val shadow = 2
        val (fill, strokeColor, shadowColor) = when (kind) {
            ButtonKind.PRIMARY -> Triple(Palette.BRAND_500, Palette.INK, Palette.INK)
            ButtonKind.INK -> Triple(Palette.INK, Palette.INK, Palette.alpha(Palette.INK, 0.35f))
            ButtonKind.SOFT -> Triple(
                Palette.BRAND_100,
                Palette.alpha(Palette.BRAND_600, 0.6f),
                Palette.alpha(Palette.BRAND_500, 0.28f),
            )
            ButtonKind.GHOST_DANGER -> Triple(
                Palette.PAPER_50,
                Palette.alpha(Palette.ROSE_DARK, 0.45f),
                Palette.alpha(Palette.INK, 0.12f),
            )
            ButtonKind.DANGER -> Triple(Palette.ROSE_DARK, Palette.INK, Palette.INK)
            else -> Triple(Palette.PAPER_50, Palette.alpha(Palette.INK, 0.7f), Palette.alpha(Palette.INK, 0.22f))
        }
        return ImageView(context).apply {
            setImageResource(iconRes)
            setColorFilter(tint)
            scaleType = ImageView.ScaleType.FIT_CENTER
            contentDescription = description
            val box = box(
                fill = fill,
                radiusDp = 10f,
                strokeDp = 1.5f,
                strokeColor = strokeColor,
                shadowDp = shadow.toFloat(),
                shadowColor = shadowColor,
            )
            background = pressable(box, Palette.alpha(Palette.INK, 0.08f))
            layoutParams = LinearLayout.LayoutParams(dp(sizeDp + shadow), dp(sizeDp + shadow))
            setPadding(dp(9), dp(9), dp(9 + shadow), dp(9 + shadow))
            isClickable = true
            isFocusable = true
            stateListAnimator = null
            setOnClickListener { onClick() }
        }
    }

    fun chip(
        label: String,
        fill: Int,
        fg: Int,
        border: Int,
        iconRes: Int? = null,
    ): TextView {
        return TextView(context).apply {
            text = label.uppercase()
            textSize = 9.5f
            setTypeface(monoMedium)
            setTextColor(fg)
            letterSpacing = 0.05f
            includeFontPadding = false
            gravity = Gravity.CENTER
            isSingleLine = true
            maxLines = 1
            ellipsize = android.text.TextUtils.TruncateAt.END
            background = box(
                fill = fill,
                radiusDp = 6f,
                strokeDp = 1f,
                strokeColor = border,
            )
            setPadding(dp(7), dp(4), dp(7), dp(4))
            if (iconRes != null) {
                val icon = icon(iconRes, fg, 10)
                setCompoundDrawables(icon, null, null, null)
                compoundDrawablePadding = dp(4)
            }
        }
    }

    fun mediaChip(mediaType: String, labelOverride: String? = null): TextView {
        val isManga = mediaType == "MANGA"
        return if (isManga) {
            chip(
                labelOverride ?: "Manga",
                fill = Palette.blend(Palette.INDIGO, Palette.PAPER_50, 0.1f),
                fg = Palette.INDIGO_DEEP,
                border = Palette.alpha(Palette.INDIGO, 0.3f),
            )
        } else {
            chip(
                labelOverride ?: "Anime",
                fill = Palette.blend(Palette.BRAND_500, Palette.PAPER_50, 0.1f),
                fg = Palette.BRAND_800,
                border = Palette.alpha(Palette.BRAND_600, 0.32f),
            )
        }
    }

    fun statusChip(status: String): TextView? {
        val clean = status.trim().uppercase()
        if (clean.isEmpty()) return null
        val (label, fill, fg, border) = when (clean) {
            "RELEASING" -> StatusSpec("Releasing", Palette.blend(Palette.SKY, Palette.PAPER_50, 0.1f), Palette.SKY_DARK, Palette.alpha(Palette.SKY_DARK, 0.28f))
            "FINISHED" -> StatusSpec("Finished", Palette.blend(Palette.EMERALD, Palette.PAPER_50, 0.1f), Palette.EMERALD_DEEP, Palette.alpha(Palette.EMERALD_DARK, 0.3f))
            "NOT_YET_RELEASED" -> StatusSpec("Not yet released", Palette.blend(Palette.AMBER, Palette.PAPER_50, 0.16f), Palette.AMBER_DEEP, Palette.alpha(Palette.AMBER_DARK, 0.32f))
            "HIATUS" -> StatusSpec("On hiatus", Palette.blend(Color.parseColor("#F97316"), Palette.PAPER_50, 0.1f), Palette.ORANGE_DARK, Palette.alpha(Palette.ORANGE_DARK, 0.28f))
            "CANCELLED" -> StatusSpec("Cancelled", Palette.blend(Palette.ROSE, Palette.PAPER_50, 0.1f), Palette.ROSE_DEEP, Palette.alpha(Palette.ROSE_DARK, 0.28f))
            else -> StatusSpec(clean.replace('_', ' ').lowercase().replaceFirstChar { it.uppercase() }, Palette.PAPER_100, Palette.INK_700, Palette.alpha(Palette.INK, 0.18f))
        }
        return chip(label, fill, fg, border)
    }

    private data class StatusSpec(val label: String, val fill: Int, val fg: Int, val border: Int)

    fun progressChip(label: String): TextView {
        return chip(label, Palette.PAPER_100, Palette.BRAND_800, Palette.alpha(Palette.BRAND_600, 0.35f))
    }

    fun segmentedButton(label: String, count: Int, active: Boolean): TextView {
        val text = SpannableString("$label $count")
        val countStart = label.length + 1
        text.setSpan(
            ForegroundColorSpan(if (active) Palette.BRAND_300 else Palette.INK_400),
            countStart,
            text.length,
            Spanned.SPAN_EXCLUSIVE_EXCLUSIVE,
        )
        return TextView(context).apply {
            this.text = text
            textSize = 10.5f
            setTypeface(monoMedium)
            letterSpacing = 0.03f
            includeFontPadding = false
            gravity = Gravity.CENTER
            isSingleLine = true
            minWidth = 0
            minimumWidth = 0
            setTextColor(if (active) Palette.PAPER_50 else Palette.INK_600)
            background = pressable(
                box(
                    fill = if (active) Palette.INK else Color.TRANSPARENT,
                    radiusDp = 8f,
                    strokeDp = 0f,
                    shadowDp = 2f,
                    shadowColor = if (active) Palette.alpha(Palette.BRAND_500, 0.9f) else Color.TRANSPARENT,
                ),
                if (active) Palette.alpha(Palette.PAPER_50, 0.2f) else Palette.alpha(Palette.INK, 0.07f),
            )
            val padH = dp(8)
            setPadding(padH, 0, padH + dp(2), dp(2))
            val h = dp(34)
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, h)
            isClickable = true
            isFocusable = true
            stateListAnimator = null
        }
    }

    fun segmentedToggle(label: String, active: Boolean): TextView {
        return TextView(context).apply {
            text = label.uppercase()
            textSize = 10.5f
            setTypeface(monoMedium)
            letterSpacing = 0.03f
            includeFontPadding = false
            gravity = Gravity.CENTER
            isSingleLine = true
            minWidth = 0
            minimumWidth = 0
            setTextColor(if (active) Palette.PAPER_50 else Palette.INK_600)
            background = pressable(
                box(
                    fill = if (active) Palette.INK else Color.TRANSPARENT,
                    radiusDp = 8f,
                    strokeDp = 0f,
                    shadowDp = 2f,
                    shadowColor = if (active) Palette.alpha(Palette.BRAND_500, 0.9f) else Color.TRANSPARENT,
                ),
                if (active) Palette.alpha(Palette.PAPER_50, 0.2f) else Palette.alpha(Palette.INK, 0.07f),
            )
            val padH = dp(12)
            setPadding(padH, 0, padH + dp(2), dp(2))
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, dp(34))
            isClickable = true
            isFocusable = true
            stateListAnimator = null
        }
    }

    fun segmentedContainer(): LinearLayout {
        return LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = box(
                fill = Palette.blend(Palette.PAPER_200, Palette.PAPER_50, 0.72f),
                radiusDp = 12f,
                strokeDp = 1.5f,
                strokeColor = Palette.alpha(Palette.INK, 0.25f),
            )
            setPadding(dp(4), dp(4), dp(4), dp(4))
        }
    }

    fun stamp(label: String, iconRes: Int? = null, tint: Int = Palette.INK_600, iconTint: Int = Palette.BRAND_600): TextView {
        return TextView(context).apply {
            text = label.uppercase()
            textSize = 10f
            setTypeface(monoMedium)
            letterSpacing = 0.08f
            setTextColor(tint)
            includeFontPadding = false
            gravity = Gravity.CENTER_VERTICAL
            isSingleLine = true
            background = box(
                fill = Palette.PAPER_50,
                radiusDp = 8f,
                strokeDp = 1.5f,
                strokeColor = Palette.alpha(Palette.INK, 0.25f),
                dashed = true,
            )
            setPadding(dp(10), dp(6), dp(10), dp(6))
            if (iconRes != null) {
                val icon = icon(iconRes, iconTint, 14)
                setCompoundDrawables(icon, null, null, null)
                compoundDrawablePadding = dp(6)
            }
        }
    }

    fun panel(radiusDp: Float = 16f, shadowDp: Float = 4f): LinearLayout {
        return LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            background = box(
                fill = Palette.PAPER_50,
                radiusDp = radiusDp,
                strokeDp = 1.5f,
                strokeColor = Palette.alpha(Palette.INK, 0.25f),
                shadowDp = shadowDp,
                shadowColor = Palette.alpha(Palette.INK, 0.13f),
            )
            val s = dp(shadowDp)
            setPadding(dp(14), dp(14), dp(14) + s, dp(14) + s)
        }
    }

    fun divider(color: Int = Palette.alpha(Palette.INK, 0.12f), heightDp: Float = 1f): View {
        return View(context).apply {
            setBackgroundColor(color)
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                dpf(heightDp).roundToInt().coerceAtLeast(1),
            )
        }
    }

    fun space(heightDp: Int): View {
        return View(context).apply {
            layoutParams = LinearLayout.LayoutParams(1, dp(heightDp))
        }
    }

    fun horizontalRuleWithEyebrow(eyebrowText: String): LinearLayout {
        return LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            val line = View(context).apply {
                setBackgroundColor(Palette.BRAND_600)
                layoutParams = LinearLayout.LayoutParams(dp(20), dp(1.5f)).apply { marginEnd = dp(8) }
            }
            addView(line)
            addView(eyebrow(eyebrowText))
        }
    }

    fun coverFrame(mediaType: String, widthDp: Int, heightDp: Int): FrameLayout {
        val frame = FrameLayout(context).apply {
            background = box(
                fill = Palette.PAPER_200,
                radiusDp = 8f,
                strokeDp = 1.5f,
                strokeColor = Palette.alpha(Palette.INK, 0.7f),
                shadowDp = 2f,
                shadowColor = Palette.alpha(Palette.INK, 0.22f),
            )
            layoutParams = LinearLayout.LayoutParams(dp(widthDp + 2), dp(heightDp + 2))
        }
        val fallback = ImageView(context).apply {
            setImageResource(if (mediaType == "MANGA") R.drawable.ic_book else R.drawable.ic_play)
            setColorFilter(Palette.INK_400)
            scaleType = ImageView.ScaleType.CENTER
            layoutParams = FrameLayout.LayoutParams(dp(widthDp), dp(heightDp), Gravity.START or Gravity.TOP).apply {
                rightMargin = dp(2)
                bottomMargin = dp(2)
                setMargins(0, 0, dp(2), dp(2))
            }
            importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
        }
        val cover = ImageView(context).apply {
            scaleType = ImageView.ScaleType.CENTER_CROP
            clipToOutline = true
            outlineProvider = object : ViewOutlineProvider() {
                override fun getOutline(view: View, outline: Outline) {
                    outline.setRoundRect(0, 0, view.width, view.height, dpf(6.5f))
                }
            }
            layoutParams = FrameLayout.LayoutParams(dp(widthDp), dp(heightDp), Gravity.START or Gravity.TOP).apply {
                setMargins(0, 0, dp(2), dp(2))
            }
            importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
        }
        frame.addView(fallback)
        frame.addView(cover)
        frame.tag = cover // so callers can pass it to CoverLoader
        return frame
    }

    fun emptyPanel(
        sealColor: Int = Palette.BRAND_500,
        sealIconRes: Int? = null,
        titleText: String,
        bodyText: String,
        actions: List<TextView>,
    ): LinearLayout {
        val panel = panel(radiusDp = 16f, shadowDp = 3f).apply {
            gravity = Gravity.CENTER_HORIZONTAL
            setPadding(dp(22), dp(28), dp(22) + dp(3), dp(28) + dp(3))
        }
        val seal = FrameLayout(context).apply {
            layoutParams = LinearLayout.LayoutParams(dp(58), dp(58)).apply {
                gravity = Gravity.CENTER_HORIZONTAL
            }
        }
        val sealBox = View(context).apply {
            background = box(
                fill = sealColor,
                radiusDp = 13f,
                strokeDp = 2f,
                strokeColor = Palette.alpha(Palette.INK, 0.8f),
                shadowDp = 2f,
                shadowColor = Palette.alpha(Palette.INK, 0.85f),
            )
            layoutParams = FrameLayout.LayoutParams(dp(52), dp(52), Gravity.CENTER).apply {
                setMargins(0, 0, 0, 0)
            }
            rotation = -2f
        }
        val iconRes = sealIconRes ?: R.drawable.ic_sparkles
        val icon = ImageView(context).apply {
            setImageResource(iconRes)
            setColorFilter(Palette.PAPER_50)
            scaleType = ImageView.ScaleType.FIT_CENTER
            layoutParams = FrameLayout.LayoutParams(dp(26), dp(26), Gravity.CENTER)
        }
        seal.addView(sealBox)
        seal.addView(icon)
        panel.addView(seal)
        val heading = heading(titleText, 21f).apply {
            gravity = Gravity.CENTER
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            ).apply { topMargin = dp(16) }
        }
        panel.addView(heading)
        val body = body(bodyText, 13f, Palette.INK_600).apply {
            gravity = Gravity.CENTER
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            ).apply { topMargin = dp(8) }
        }
        panel.addView(body)
        if (actions.isNotEmpty()) {
            val row = LinearLayout(context).apply {
                orientation = LinearLayout.VERTICAL
                gravity = Gravity.CENTER_HORIZONTAL
                layoutParams = LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    ViewGroup.LayoutParams.WRAP_CONTENT,
                ).apply { topMargin = dp(18) }
            }
            actions.forEachIndexed { index, action ->
                val height = action.layoutParams?.height?.takeIf { it > 0 }
                    ?: ViewGroup.LayoutParams.WRAP_CONTENT
                val lp = LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.WRAP_CONTENT,
                    height,
                ).apply { topMargin = if (index == 0) 0 else dp(8) }
                action.layoutParams = lp
                row.addView(action)
            }
            panel.addView(row)
        }
        return panel
    }
}

/** Wraps a drawable and forces a compact intrinsic size for compound drawables. */
class SizedDrawable(private val inner: Drawable, private val size: Int) : Drawable() {
    override fun getIntrinsicWidth(): Int = size
    override fun getIntrinsicHeight(): Int = size

    override fun setBounds(left: Int, top: Int, right: Int, bottom: Int) {
        super.setBounds(left, top, right, bottom)
        inner.setBounds(left, top, right, bottom)
    }

    override fun draw(canvas: Canvas) {
        inner.draw(canvas)
    }

    override fun setAlpha(alpha: Int) {
        inner.alpha = alpha
    }

    override fun setColorFilter(colorFilter: ColorFilter?) {
        inner.colorFilter = colorFilter
    }

    @Deprecated("Deprecated in Java")
    override fun getOpacity(): Int = inner.opacity
}

/**
 * Paper-on-ink bottom sheet used for pairing, adding titles, settings actions
 * and browser menus. Keeps system AlertDialog chrome out of the editorial UI.
 */
class SheetDialog(
    private val activity: Activity,
    private val ui: Ui,
    eyebrow: String?,
    title: String,
    subtitle: String? = null,
) {
    val dialog = Dialog(activity)
    val content: LinearLayout
    private val scroll: ScrollView

    init {
        val root = LinearLayout(activity).apply {
            orientation = LinearLayout.VERTICAL
            background = GradientDrawable().apply {
                shape = GradientDrawable.RECTANGLE
                setColor(Palette.PAPER_50)
                cornerRadii = floatArrayOf(
                    ui.dpf(22f), ui.dpf(22f),
                    ui.dpf(22f), ui.dpf(22f),
                    0f, 0f,
                    0f, 0f,
                )
                setStroke(ui.dp(1.5f), Palette.alpha(Palette.INK, 0.22f))
            }
            setPadding(0, ui.dp(8), 0, ui.dp(12))
        }
        // grab handle
        val handle = View(activity).apply {
            background = ui.box(Palette.alpha(Palette.INK, 0.22f), 2f, 0f)
            layoutParams = LinearLayout.LayoutParams(ui.dp(40), ui.dp(4)).apply {
                gravity = Gravity.CENTER_HORIZONTAL
                topMargin = ui.dp(2)
                bottomMargin = ui.dp(10)
            }
        }
        root.addView(handle)

        content = LinearLayout(activity).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(ui.dp(20), 0, ui.dp(20), ui.dp(4))
        }
        if (!eyebrow.isNullOrBlank()) {
            content.addView(ui.eyebrow(eyebrow))
        }
        content.addView(ui.heading(title, 23f).apply {
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            ).apply { topMargin = ui.dp(6) }
        })
        if (!subtitle.isNullOrBlank()) {
            content.addView(ui.body(subtitle, 12.5f, Palette.INK_600).apply {
                layoutParams = LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    ViewGroup.LayoutParams.WRAP_CONTENT,
                ).apply { topMargin = ui.dp(7) }
            })
        }
        scroll = ScrollView(activity).apply {
            isFillViewport = false
            overScrollMode = View.OVER_SCROLL_IF_CONTENT_SCROLLS
            addView(content, ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT))
        }
        root.addView(scroll, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT))

        dialog.requestWindowFeature(Window.FEATURE_NO_TITLE)
        dialog.setContentView(root)
        dialog.window?.apply {
            setBackgroundDrawable(ColorDrawable(Color.TRANSPARENT))
            setLayout(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
            setGravity(Gravity.BOTTOM)
            setDimAmount(0.55f)
            addFlags(WindowManager.LayoutParams.FLAG_DIM_BEHIND)
            setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE)
        }
        dialog.setOnShowListener {
            val window = dialog.window ?: return@setOnShowListener
            val decor = window.decorView
            val maxHeight = (activity.resources.displayMetrics.heightPixels * 0.9f).toInt()
            decor.post {
                if (decor.height > maxHeight) {
                    window.setLayout(ViewGroup.LayoutParams.MATCH_PARENT, maxHeight)
                }
            }
        }
    }

    fun add(view: View) {
        content.addView(view)
    }

    fun addSpacer(dp: Int) {
        content.addView(View(activity).apply {
            layoutParams = LinearLayout.LayoutParams(1, ui.dp(dp))
        })
    }

    fun addActionRow(vararg buttons: TextView, stacked: Boolean = false) {
        val row = LinearLayout(activity).apply {
            orientation = if (stacked) LinearLayout.VERTICAL else LinearLayout.HORIZONTAL
            gravity = if (stacked) Gravity.CENTER_HORIZONTAL else Gravity.END
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            ).apply { topMargin = ui.dp(18) }
        }
        buttons.forEachIndexed { index, button ->
            if (stacked) {
                button.layoutParams = LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    button.layoutParams?.height ?: ui.dp(42),
                ).apply { topMargin = if (index == 0) 0 else ui.dp(8) }
                row.addView(button)
            } else {
                button.layoutParams = LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.WRAP_CONTENT,
                    button.layoutParams?.height ?: ui.dp(42),
                ).apply { leftMargin = if (index == 0) 0 else ui.dp(8) }
                row.addView(button)
            }
        }
        content.addView(row)
    }

    fun show() {
        dialog.show()
    }

    fun dismiss() {
        if (dialog.isShowing) dialog.dismiss()
    }
}

/** A tappable row used inside sheets and the browse screen. */
fun Ui.optionRow(
    iconRes: Int,
    title: String,
    subtitle: String? = null,
    tint: Int = Palette.INK,
    iconTint: Int = Palette.BRAND_700,
    active: Boolean = false,
    onClick: () -> Unit,
): LinearLayout {
    return LinearLayout(context).apply {
        orientation = LinearLayout.HORIZONTAL
        gravity = Gravity.CENTER_VERTICAL
        background = pressable(
            box(
                fill = if (active) Palette.BRAND_50 else Palette.PAPER_50,
                radiusDp = 12f,
                strokeDp = 1.5f,
                strokeColor = if (active) Palette.BRAND_600 else Palette.alpha(Palette.INK, 0.18f),
                shadowDp = 2f,
                shadowColor = if (active) Palette.alpha(Palette.BRAND_500, 0.25f) else Palette.alpha(Palette.INK, 0.08f),
            ),
        )
        val s = dp(2)
        setPadding(dp(12), dp(10), dp(12) + s, dp(10) + s)
        layoutParams = LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            ViewGroup.LayoutParams.WRAP_CONTENT,
        )
        val tile = FrameLayout(context).apply {
            background = box(
                fill = Palette.PAPER_100,
                radiusDp = 9f,
                strokeDp = 1.5f,
                strokeColor = Palette.alpha(Palette.INK, 0.15f),
            )
            layoutParams = LinearLayout.LayoutParams(dp(36), dp(36)).apply { rightMargin = dp(11) }
        }
        tile.addView(ImageView(context).apply {
            setImageResource(iconRes)
            setColorFilter(iconTint)
            scaleType = ImageView.ScaleType.FIT_CENTER
            layoutParams = FrameLayout.LayoutParams(dp(18), dp(18), Gravity.CENTER)
        })
        addView(tile)
        val column = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
        }
        column.addView(text(title, 14f, sansSemibold, tint))
        if (!subtitle.isNullOrBlank()) {
            column.addView(text(subtitle, 11.5f, sans, Palette.INK_500).apply {
                layoutParams = LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    ViewGroup.LayoutParams.WRAP_CONTENT,
                ).apply { topMargin = dp(2) }
                maxLines = 2
                ellipsize = android.text.TextUtils.TruncateAt.END
            })
        }
        addView(column)
        isClickable = true
        isFocusable = true
        stateListAnimator = null
        setOnClickListener { onClick() }
    }
}
