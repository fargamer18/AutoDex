package app.autodex

import android.app.Activity
import android.os.Handler
import android.os.Looper
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.view.WindowInsets
import android.widget.ArrayAdapter
import android.widget.BaseAdapter
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ListView
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.Spinner
import android.widget.TextView
import android.widget.Toast
import java.util.concurrent.Executors

/** The scaffold every screen draws into: one scrolling column above the tab bar, one background worker, and a screen
 *  counter so that a result arriving after the user moved on is dropped. Plain framework views, no UI library. */
class Ui(private val a: Activity, private val session: Session) {
    val worker = Executors.newSingleThreadExecutor()
    val main = Handler(Looper.getMainLooper())
    val body = column()
    val tabs = LinearLayout(a)
    private val scroll = ScrollView(a).apply { addView(body) }
    private val content = FrameLayout(a).apply { addView(scroll) }
    val root = column(0).apply {
        addView(content, LinearLayout.LayoutParams(MATCH_PARENT, 0, 1f))
        addView(tabs)
        setOnApplyWindowInsetsListener { v, i ->
            val b = i.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.ime() or WindowInsets.Type.displayCutout())
            v.setPadding(b.left, b.top, b.right, b.bottom); WindowInsets.CONSUMED
        }
    }

    /** Bumped on navigation; late results for an old screen are dropped. */
    var screen = 0
        private set
    /** Told on every new screen whether it is a home screen (Back leaves the app) or not (Back returns to Spot). */
    var onScreen: (home: Boolean) -> Unit = {}
    /** A list screen was replaced by the scrolling body (the garage drops its thumbnails). */
    var onListClosed: () -> Unit = {}
    /** The server ended the session (expired, revoked elsewhere): sign in again. */
    var onSessionEnded: () -> Unit = {}

    fun dp(v: Int) = (v * a.resources.displayMetrics.density).toInt()
    fun column(pad: Int = 16) = LinearLayout(a).apply { orientation = LinearLayout.VERTICAL; dp(pad).let { setPadding(it, it, it, it) } }

    fun clear(title: String, home: Boolean = false) {
        screen++; onScreen(home); body.removeAllViews(); tabs.visibility = View.VISIBLE
        if (scroll.parent == null) { content.removeAllViews(); content.addView(scroll); onListClosed() }
        text(title, 24f)
    }

    /** Show a long list in place of the scrolling body, so only the rows on screen exist. */
    fun showList(title: String, adapter: BaseAdapter, header: List<View> = emptyList()) {
        val l = ListView(a).apply { addHeaderView(TextView(a).apply { text = title; textSize = 24f; dp(16).let { setPadding(it, it, it, dp(6)) } }, null, false)
            for (h in header) addHeaderView(h, null, false); this.adapter = adapter; divider = null }
        content.removeAllViews(); content.addView(l)
    }

    fun text(s: String, size: Float = 16f, into: LinearLayout = body) = TextView(a).apply { text = s; textSize = size; setPadding(0, dp(6), 0, dp(6)) }.also { into.addView(it) }
    fun button(s: String, into: LinearLayout = body, f: (Button) -> Unit) = Button(a).apply { text = s; isAllCaps = false; setOnClickListener { f(this) } }.also { into.addView(it, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT)) }
    fun field(hint: String, type: Int, value: String = "") = EditText(a).apply { this.hint = hint; inputType = type; setText(value); isSingleLine = true }.also { body.addView(it) }
    fun toast(s: String) = Toast.makeText(a, s, Toast.LENGTH_LONG).show()
    fun regionPicker(selected: String) = Spinner(a).apply {
        adapter = ArrayAdapter(a, android.R.layout.simple_spinner_dropdown_item, REGIONS.map { it.second })
        setSelection(REGIONS.indexOfFirst { it.first == selected }.coerceAtLeast(0))
    }.also { body.addView(it) }

    /** Run [work] off the main thread, then [done] if the user is still on the same screen. */
    fun <T> load(work: () -> T, fail: () -> Unit = {}, done: (T) -> Unit) {
        val at = screen
        val spin = ProgressBar(a).also { body.addView(it) }
        worker.execute {
            val r = runCatching(work)
            main.post {
                if (a.isDestroyed || at != screen) return@post
                body.removeView(spin)
                r.onSuccess(done).onFailure {
                    // Session gone (expired, revoked elsewhere): sign in again. Photos stay, tagged with their account.
                    if (it is ApiError && it.code == 401 && session.tokens.get() != null) { session.tokens.clear(); onSessionEnded() }
                    else fail()
                    toast(if (it is ApiError) it.message!! else "Could not reach the server")
                }
            }
        }
    }
}

/** Base of the screen groups: the scaffold's helpers under short names, the session, and the other screens via [app]. */
abstract class Screens(protected val app: MainActivity) {
    protected val ui get() = app.ui
    protected val session get() = app.session
    protected val net get() = app.session.net
    protected val body get() = app.ui.body
    protected fun dp(v: Int) = ui.dp(v)
    protected fun column(pad: Int = 16) = ui.column(pad)
    protected fun clear(title: String, home: Boolean = false) = ui.clear(title, home)
    protected fun text(s: String, size: Float = 16f, into: LinearLayout = body) = ui.text(s, size, into)
    protected fun button(s: String, into: LinearLayout = body, f: (Button) -> Unit) = ui.button(s, into, f)
    protected fun field(hint: String, type: Int, value: String = "") = ui.field(hint, type, value)
    protected fun toast(s: String) = ui.toast(s)
    protected fun <T> load(work: () -> T, fail: () -> Unit = {}, done: (T) -> Unit) = ui.load(work, fail, done)
}
