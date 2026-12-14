package app.autodex

import android.app.Activity
import android.app.AlertDialog
import android.content.ClipData
import android.content.Intent
import android.graphics.Bitmap
import android.net.Uri
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.util.Log
import android.provider.MediaStore
import android.text.InputType
import android.view.MotionEvent
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.view.WindowInsets
import android.util.LruCache
import android.widget.ArrayAdapter
import android.widget.BaseAdapter
import android.widget.Button
import android.widget.FrameLayout
import android.widget.ListView
import android.widget.EditText
import android.widget.HorizontalScrollView
import android.window.OnBackInvokedCallback
import android.window.OnBackInvokedDispatcher
import android.content.res.Configuration
import android.view.WindowInsetsController
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.Spinner
import android.widget.TextView
import android.widget.Toast
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.concurrent.Executors

private const val CAMERA = 1
private const val GALLERY = 2
private const val MAX_PHOTOS = 4
/** Up to this many vehicles the Pokédex lists them all, grouped by make; past it, makes open one at a time. */
private const val FLAT_DEX = 200
/** Bug reports. The repository is private: testers are its collaborators. */
private const val ISSUES = "https://github.com/fargamer18/AutoDex/issues"
private val REGIONS = listOf("gcc" to "GCC", "europe" to "Europe", "north_america" to "North America", "asia_pacific" to "Asia-Pacific", "global" to "Elsewhere")

class MainActivity : Activity() {
    private val prefs by lazy { getSharedPreferences("autodex", MODE_PRIVATE) }
    private val tokens by lazy { SecretStore(prefs, "token") }
    /** A session whose logout did not reach the server (offline). Revoked at the next chance, then forgotten. */
    private val revoke by lazy { SecretStore(prefs, "revoke") }
    private val net by lazy { Net({ server() }, { tokens.get() }) }
    private val worker = Executors.newSingleThreadExecutor()
    private val ui = Handler(Looper.getMainLooper())
    private lateinit var body: LinearLayout
    private lateinit var tabs: LinearLayout
    private lateinit var content: FrameLayout
    private lateinit var scroll: ScrollView
    /** The account's region as the server has it; null until known, "" when the account has none yet. */
    private var region: String? = null
    /** Garage thumbnails, bounded by bytes. Only rows on screen ask for one, so memory no longer grows with the garage. */
    private val thumbs = object : LruCache<Long, Bitmap>(12 shl 20) { override fun sizeOf(k: Long, b: Bitmap) = b.byteCount }
    private val thumbWorker = Executors.newSingleThreadExecutor()
    private var screen = 0 // bumped on navigation; late results for an old screen are dropped
    private val shots = ArrayList<File>()
    private var autoHidden = false
    private var cameraAt = 0L
    private var modelNote: String? = null
    private var cars = 0
    private var noteAsked = false
    private val photosDir by lazy { File(filesDir, "photos").apply { mkdirs() } }

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        state?.getStringArrayList("shots")?.mapTo(shots) { File(it) }
        // A capture left behind by a crash still holds the camera's EXIF. Keep it only while the camera is in front.
        // The same goes for shots that were never identified: their plates are not hidden yet.
        if (state == null) { Files.dir(this).listFiles()?.forEach { it.delete() }; photosDir.listFiles { f -> f.name.startsWith("new-") }?.forEach { it.delete() } }
        body = column(); tabs = LinearLayout(this)
        val root = column(0)
        scroll = ScrollView(this).apply { addView(body) }
        content = FrameLayout(this).apply { addView(scroll) }
        root.addView(content, LinearLayout.LayoutParams(MATCH_PARENT, 0, 1f))
        root.addView(tabs)
        root.setOnApplyWindowInsetsListener { v, i ->
            val b = i.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.ime() or WindowInsets.Type.displayCutout())
            v.setPadding(b.left, b.top, b.right, b.bottom); WindowInsets.CONSUMED
        }
        setContentView(root)
        val light = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS or WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS
        val night = resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK == Configuration.UI_MODE_NIGHT_YES
        window.insetsController?.setSystemBarsAppearance(if (night) 0 else light, light)
        for ((n, f) in listOf("Spot" to ::spot, "Pokédex" to ::pokedex, "Garage" to ::garage, "Goals" to ::goals, "Friends" to ::friends, "Me" to ::me))
            tabs.addView(Button(this, null, android.R.attr.borderlessButtonStyle).apply { text = n; isAllCaps = false; textSize = 12f; maxLines = 1; minWidth = 0; minimumWidth = 0; setPadding(0, 0, 0, 0); setOnClickListener { f() } }, LinearLayout.LayoutParams(0, dp(48), 1f))
        if (tokens.get() == null) login() else spot()
        revokePending()
        if (state == null) shared(intent)
    }

    override fun onNewIntent(i: Intent) { super.onNewIntent(i); setIntent(i); shared(i) }

    /** A photo shared from another app joins the current set, like one picked from the gallery. */
    private fun shared(i: Intent?) {
        if (i?.action != Intent.ACTION_SEND || shots.size >= MAX_PHOTOS) return
        val src = i.getParcelableExtra(Intent.EXTRA_STREAM, Uri::class.java) ?: return
        // Any app can send this intent. Only content from another app is taken: a file:// path or our own provider would
        // let it make AutoDex read, and upload, a file of its own choosing from AutoDex's private storage.
        Policy.refuseShare(src.scheme, src.authority, tokens.get() != null)?.let { return toast(it) }
        add(src)
    }

    private fun add(src: Uri) {
        val dst = File(photosDir, "new-${System.nanoTime()}.jpg"); val t = SystemClock.elapsedRealtime()
        spot()
        load({ perf("sanitize_wait_ms", SystemClock.elapsedRealtime() - t); try { Images.sanitize(this, src, dst) } finally { File(Files.dir(this), "capture.jpg").delete() } }) {
            perf("sanitize_ms", SystemClock.elapsedRealtime() - t); shots.add(dst); spot()
        }
    }

    /** Timings for bench scripts; no personal data. */
    private fun perf(k: String, ms: Long) = Log.i("AutoDexPerf", "$k=$ms")
    private val devServer by lazy { getString(R.string.dev_server) }

    /** In a development build a saved plain-HTTP LAN address follows the build's address, so a new PC address needs no typing. */
    private fun server(): String {
        val s = prefs.getString("server", "")!!
        return if (devServer.isNotEmpty() && s.startsWith("http://") && host(s) != "127.0.0.1") devServer else s
    }

    private fun host(s: String): String? = try { java.net.URI(s).host } catch (_: Exception) { null }

    /** HTTPS anywhere; plain HTTP only to this device or to the development build's own address. The host is parsed, so
     *  "http://127.0.0.1.example.com" or "https://good@evil" are not mistaken for something else. */
    private val release by lazy { resources.getBoolean(R.bool.release) }
    private fun allowedServer(s: String) = Policy.allowedServer(s, devServer, release)

    /** Everything this account left on the phone: garage photos, thumbnails, shots not yet identified, shared files.
     *  Only AutoDex's own copies; the gallery and the server are untouched. */
    private fun wipeLocal() {
        shots.clear(); thumbs.evictAll()
        photosDir.listFiles()?.forEach { it.delete() }
        Files.dir(this).listFiles()?.forEach { it.delete() }
        prefs.edit().remove("photos_owner").remove("region").apply()
    }

    /** Sign out here; the server session is revoked now if possible, otherwise at the next start or login. */
    private fun signOut() {
        val t = tokens.get()
        tokens.clear(); region = null; wipeLocal()
        if (t != null) { revoke.set(t); revokePending() }
        login()
    }

    private fun revokePending() {
        val t = revoke.get() ?: return
        worker.execute {
            val r = runCatching { Net({ server() }, { t }).post("/v1/auth/logout", JSONObject()) }
            // Done when the server answered at all: 204, or 401 because the session had already ended.
            if (r.isSuccess || (r.exceptionOrNull() as? ApiError)?.code == 401) revoke.clear()
        }
    }

    override fun onSaveInstanceState(o: Bundle) { super.onSaveInstanceState(o); o.putStringArrayList("shots", ArrayList(shots.map { it.path })) }
    override fun onDestroy() { worker.shutdown(); thumbWorker.shutdownNow(); thumbs.evictAll(); super.onDestroy() }

    // --- helpers ---
    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()
    private fun column(pad: Int = 16) = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; dp(pad).let { setPadding(it, it, it, it) } }
    private val back = OnBackInvokedCallback { spot() }
    /** Back returns to the Spot screen, and from there leaves the app. */
    private fun backToSpot(on: Boolean) {
        onBackInvokedDispatcher.unregisterOnBackInvokedCallback(back)
        if (on) onBackInvokedDispatcher.registerOnBackInvokedCallback(OnBackInvokedDispatcher.PRIORITY_DEFAULT, back)
    }
    private fun clear(title: String, home: Boolean = false) {
        screen++; backToSpot(!home); body.removeAllViews(); tabs.visibility = View.VISIBLE
        if (scroll.parent == null) { content.removeAllViews(); content.addView(scroll); thumbs.evictAll() }
        text(title, 24f)
    }
    /** Show a long list in place of the scrolling body, so only the rows on screen exist. */
    private fun showList(title: String, adapter: BaseAdapter, header: List<View> = emptyList()) {
        val l = ListView(this).apply { addHeaderView(TextView(this@MainActivity).apply { text = title; textSize = 24f; dp(16).let { setPadding(it, it, it, dp(6)) } }, null, false)
            for (h in header) addHeaderView(h, null, false); this.adapter = adapter; divider = null }
        content.removeAllViews(); content.addView(l)
    }
    private fun text(s: String, size: Float = 16f, into: LinearLayout = body) = TextView(this).apply { text = s; textSize = size; setPadding(0, dp(6), 0, dp(6)) }.also { into.addView(it) }
    private fun button(s: String, into: LinearLayout = body, f: (Button) -> Unit) = Button(this).apply { text = s; isAllCaps = false; setOnClickListener { f(this) } }.also { into.addView(it, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT)) }
    private fun field(hint: String, type: Int, value: String = "") = EditText(this).apply { this.hint = hint; inputType = type; setText(value); isSingleLine = true }.also { body.addView(it) }
    private fun toast(s: String) = Toast.makeText(this, s, Toast.LENGTH_LONG).show()

    /** Run [work] off the main thread, then [done] if the user is still on the same screen. */
    private fun <T> load(work: () -> T, fail: () -> Unit = {}, done: (T) -> Unit) {
        val at = screen
        val spin = ProgressBar(this).also { body.addView(it) }
        worker.execute {
            val r = runCatching(work)
            ui.post {
                if (isDestroyed || at != screen) return@post
                body.removeView(spin)
                r.onSuccess(done).onFailure {
                    // Session gone (expired, revoked elsewhere): sign in again. Photos stay, tagged with their account.
                    if (it is ApiError && it.code == 401 && tokens.get() != null) { tokens.clear(); login() }
                    else fail()
                    toast(if (it is ApiError) it.message!! else "Could not reach the server")
                }
            }
        }
    }

    private fun name(v: JSONObject) = listOf(v.getString("make"), v.getString("model"), v.getString("generation")).distinct().joinToString(" ")
    private fun years(v: JSONObject): String = if (v.isNull("year_from")) "" else "${v.getInt("year_from")}–${if (v.isNull("year_to")) "" else v.getInt("year_to")}"

    // --- screens ---
    private fun login() {
        clear("AutoDex", home = true); tabs.visibility = View.GONE
        val server = field("Server, e.g. https://autodex.example", InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI, server().ifEmpty { devServer })
        if (devServer.isNotEmpty()) text("Development build: plain HTTP is allowed to $devServer only.", 13f)
        val user = field("Username", InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS)
        val pass = field("Password (10+ characters)", InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD)
        val invite = field("Invitation code (new accounts, if the server asks)", InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS)
        fun go(path: String) {
            val s = server.text.toString().trim().trimEnd('/')
            if (!allowedServer(s)) return toast("The server address must start with https://")
            prefs.edit().putString("server", s).apply()
            val q = JSONObject().put("username", user.text.toString().trim()).put("password", pass.text.toString())
            if (path.endsWith("register") && invite.text.isNotBlank()) q.put("invite", invite.text.toString().trim())
            val name = user.text.toString().trim()
            load({ net.post(path, q)!!.getString("token") }) {
                // Photos left by another account (e.g. after its session expired) are not shown to, or kept for, this one.
                if (Policy.otherAccount(prefs.getString("photos_owner", null), name)) wipeLocal()
                prefs.edit().putString("photos_owner", name).apply()
                tokens.set(it); region = null; spot()
            }
        }
        button("Log in") { go("/v1/auth/login") }
        button("Create account") { go("/v1/auth/register") }
        text("No email is collected, so a lost password cannot be recovered.", 13f)
        text("Experimental alpha for invited testers · version ${version()}", 13f).setTextColor(0xFFE65100.toInt())
    }

    private fun version(): String = packageManager.getPackageInfo(packageName, 0).let { "${it.versionName} (${it.longVersionCode})" }

    private fun spot() {
        clear("Spot a car", home = true)
        modelNote?.let { text("⚠ $it", 14f).setTextColor(0xFFE65100.toInt()) }
        if (cars > 0) text("Experimental alpha · recognises $cars car models", 13f)
        if (modelNote == null && !noteAsked) { noteAsked = true; load({ net.obj("/v1/about") }) { a -> cars = a.optInt("classes"); modelNote = a.str("model_note"); if (cars > 0 || modelNote != null) spot() } }
        text("Take one to four photos of the same car from different angles.")
        val row = LinearLayout(this); body.addView(HorizontalScrollView(this).apply { addView(row) })
        for (f in shots) Images.load(f, 400)?.let { b -> row.addView(ImageView(this).apply { setImageBitmap(b); adjustViewBounds = true; contentDescription = "Photo"; setPadding(0, 0, dp(8), 0) }, LinearLayout.LayoutParams(WRAP_CONTENT, dp(130))) }
        if (shots.size < MAX_PHOTOS) {
            button("Take photo") {
                val i = Intent(MediaStore.ACTION_IMAGE_CAPTURE).putExtra(MediaStore.EXTRA_OUTPUT, Files.uri(File(Files.dir(this), "capture.jpg")))
                i.clipData = ClipData.newRawUri("", i.getParcelableExtra(MediaStore.EXTRA_OUTPUT, Uri::class.java))
                i.addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION or Intent.FLAG_GRANT_READ_URI_PERMISSION)
                try { cameraAt = SystemClock.elapsedRealtime(); startActivityForResult(i, CAMERA) } catch (_: android.content.ActivityNotFoundException) { toast("No camera app found") }
            }
            button("Choose from gallery") { startActivityForResult(Intent(Intent.ACTION_GET_CONTENT).setType("image/*").addCategory(Intent.CATEGORY_OPENABLE), GALLERY) }
        }
        if (shots.isEmpty()) return
        button("Start over") { shots.forEach { it.delete() }; shots.clear(); spot() }
        // The region is part of the account (it sets game tiers, and changes at most once a week under Me).
        // Only an account without one is asked here.
        val known = region
        var pick: Spinner? = null
        if (known.isNullOrEmpty()) { text("Region (sets the game tier, can change once a week; your location is never sent)", 13f); pick = regionPicker(prefs.getString("region", "gcc")!!) }
        else text("Region: ${label(known)} · change it under Me", 13f)
        if (known == null) load({ net.obj("/v1/me").str("region").orEmpty() }) { region = it; if (it.isNotEmpty()) spot() }
        button("Identify") { b ->
            b.isEnabled = false
            val r = pick?.let { REGIONS[it.selectedItemPosition].first }?.also { prefs.edit().putString("region", it).apply() }
            val send = shots.toList()
            val t0 = SystemClock.elapsedRealtime()
            load({
                val a = net.identify(send, r.takeIf { region.isNullOrEmpty() })
                if (r != null) region = r
                perf("identify_ms", SystemClock.elapsedRealtime() - t0)
                // Plates go before anything is kept; the server has its answer already.
                a.optJSONArray("plates")?.let { for (i in send.indices) Images.hidePlates(send[i], boxes(it.getJSONArray(i))) }
                a
            }, { b.isEnabled = true }) { autoHidden = !it.isNull("plates"); result(it) }
        }
    }

    private fun label(r: String) = REGIONS.find { it.first == r }?.second ?: r
    private fun regionPicker(selected: String) = Spinner(this).apply {
        adapter = ArrayAdapter(this@MainActivity, android.R.layout.simple_spinner_dropdown_item, REGIONS.map { it.second })
        setSelection(REGIONS.indexOfFirst { it.first == selected }.coerceAtLeast(0))
    }.also { body.addView(it) }

    @Deprecated("The framework has no replacement without androidx")
    override fun onActivityResult(req: Int, res: Int, data: Intent?) {
        super.onActivityResult(req, res, data)
        if (res != RESULT_OK) return
        val src = if (req == CAMERA) Files.uri(File(Files.dir(this), "capture.jpg")) else data?.data ?: return
        if (req == CAMERA) perf("camera_roundtrip_ms", SystemClock.elapsedRealtime() - cameraAt)
        add(src)
    }

    private fun boxes(a: JSONArray) = List(a.length()) { i -> a.getJSONArray(i).let { q -> FloatArray(4) { q.getDouble(it).toFloat() } } }

    private fun result(r: JSONObject) {
        val sid = r.getLong("sighting_id"); val known = r.getBoolean("known"); val preds = r.getJSONArray("predictions").objects()
        clear(if (known) "Is it one of these?" else "Not recognised")
        if (r.optBoolean("development")) text("⚠ Development model: these answers are not a real identification.", 14f).setTextColor(0xFFE65100.toInt())
        if (!known) text("This does not look enough like any car AutoDex knows. You can tell us what it is.")
        else for (p in preds) button("${name(p)}  ${years(p)}\n${(p.getDouble("confidence") * 100).toInt()}% confident") { claim(sid, p) }
        button(if (known) "None of these" else "Suggest the right car") { correct(sid) }
    }

    private fun claim(sid: Long, p: JSONObject) {
        val vid = p.getString("vehicle_id")
        clear(name(p))
        load({ net.obj("/v1/vehicles/$vid") }) { v ->
            val variants = v.getJSONArray("variants").objects()
            val pick = Spinner(this).apply { adapter = ArrayAdapter(this@MainActivity, android.R.layout.simple_spinner_dropdown_item, listOf("Standard model") + variants.map { it.getString("name") }) }
            if (variants.isNotEmpty()) { text("Special edition?"); body.addView(pick) }
            button("Add to garage") { b ->
                b.isEnabled = false
                val q = JSONObject().put("vehicle_id", vid)
                if (pick.selectedItemPosition > 0) q.put("variant_id", variants[pick.selectedItemPosition - 1].getString("id"))
                load({ net.post("/v1/sightings/$sid/claim", q)!! }, { b.isEnabled = true }) { c ->
                    keepPhoto(sid)
                    clear(if (c.getBoolean("first_catch")) "New catch!" else "Caught again")
                    val tier = c.getInt("tier")
                    text(name(p), 20f); text("Game tier: " + Images.TIER_NAMES[tier - 1]).setTextColor(Images.TIER_COLORS[tier - 1])
                    text("+${c.getInt("xp_awarded")} XP · level ${c.getInt("level")}")
                    if (c.optBoolean("development")) text("⚠ Development model: test entry, no XP or achievements.", 14f).setTextColor(0xFFE65100.toInt())
                    val won = c.getJSONArray("new_achievements")
                    for (i in 0 until won.length()) text("🏆 " + achievement(won.getString(i)))
                    button("Make a discovery card") { card(sid, name(p), years(p), tier) }
                    button("Spot another") { spot() }
                }
            }
        }
    }

    /** The first photo stays on this phone for the garage and card; the others are deleted. */
    private fun keepPhoto(sid: Long) { shots.firstOrNull()?.renameTo(File(photosDir, "$sid.jpg")); shots.drop(1).forEach { it.delete() }; shots.clear() }

    /** A search box instead of a list of the whole catalogue, which stops working long before 10,000 cars. */
    private fun correct(sid: Long) {
        clear("What is it?")
        text("Moderators check suggestions before they count.")
        var chosen: JSONObject? = null
        val picked = text("No car chosen: the note alone will be sent.", 14f)
        val find = field("Search AutoDex's cars, e.g. land cruiser", InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS)
        val hits = column(0).also { body.addView(it) }
        button("Search") {
            val q = find.text.toString().trim()
            if (q.isEmpty()) return@button
            hits.removeAllViews()
            load({ net.arr("/v1/vehicles?q=" + Uri.encode(q)).objects() }) { found ->
                if (found.isEmpty()) text("No match. Describe it in the note instead.", 14f, hits)
                for (v in found) button("${name(v)}  ${years(v)}", hits) { chosen = v; picked.text = "Chosen: ${name(v)}"; hits.removeAllViews() }
            }
        }
        val note = field("Make, model, year or a note", InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_SENTENCES)
        button("Send") { b ->
            b.isEnabled = false
            val q = JSONObject().put("note", note.text.toString())
            chosen?.let { q.put("vehicle_id", it.getString("id")) }
            load({ net.post("/v1/sightings/$sid/correction", q) }, { b.isEnabled = true }) { keepPhoto(sid); toast("Thanks! A moderator will check it."); spot() }
        }
    }

    /** Grouped by manufacturer with progress per make. A small catalogue is listed whole; a large one opens make by make. */
    private fun pokedex() {
        clear("Pokédex")
        load({
            val makes = net.arr("/v1/pokedex/makes").objects()
            makes to (if (makes.sumOf { it.getInt("total") } <= FLAT_DEX) net.arr("/v1/pokedex").objects() else null)
        }) { (makes, all) ->
            text("${makes.sumOf { it.getInt("caught") }} of ${makes.sumOf { it.getInt("total") }} caught")
            for (m in makes) {
                val make = m.getString("make")
                val head = text("$make  ${m.getInt("caught")}/${m.getInt("total")}", 18f).apply { setPadding(0, dp(14), 0, dp(2)) }
                body.addView(ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply { max = m.getInt("total"); progress = m.getInt("caught") })
                if (all != null) all.filter { it.getString("make") == make }.forEach { dexRow(it) }
                else head.apply { minHeight = dp(44); setOnClickListener { makePage(make) } }
            }
        }
    }

    private fun dexRow(v: JSONObject, into: LinearLayout = body) {
        val n = v.getInt("times_caught")
        text((if (n > 0) "● " else "○ ") + name(v) + (if (n > 1) " ×$n" else ""), into = into).apply { if (n == 0) alpha = .55f; minHeight = dp(44); setOnClickListener { vehicle(v.getString("id")) } }
    }

    private fun makePage(make: String) {
        clear(make)
        load({ net.arr("/v1/pokedex?make=" + Uri.encode(make)).objects() }) { all ->
            text("${all.count { it.getInt("times_caught") > 0 }} of ${all.size} caught"); all.forEach { dexRow(it) }
        }
    }

    private fun vehicle(id: String) {
        clear("")
        load({ net.obj("/v1/vehicles/$id") }) { v ->
            text(name(v), 22f); text("${years(v)} · ${v.getString("body")}")
            for (r in v.getJSONArray("rarity").objects()) text((REGIONS.find { it.first == r.getString("region") }?.second?.takeIf { r.getString("region") != "global" } ?: "Worldwide") + ": " + Images.TIER_NAMES[r.getInt("tier") - 1])
            text("Game tiers are our own choice, not registration figures.", 13f)
            val specs = v.getJSONArray("specs").objects()
            if (specs.isEmpty()) text("No verified specifications yet.", 14f)
            for (s in specs) text("${s.getString("key")}: ${s.getString("value")}\nSource: ${s.getString("source")}", 14f)
            val e = v.getJSONArray("variants").objects(); if (e.isNotEmpty()) text("Special editions: " + e.joinToString { it.getString("name") })
        }
    }

    /** A recycled list with small thumbnails decoded on demand. It used to decode every photo at 700 px up front:
     *  with the server's 500-entry page that is several hundred MB, far past the app's heap. */
    private fun garage() {
        clear("Garage")
        load({ net.arr("/v1/garage").objects() }) { all ->
            if (all.isEmpty()) return@load text("Nothing here yet. Go and spot something!").let { }
            val at = screen
            showList("Garage", object : BaseAdapter() {
                override fun getCount() = all.size
                override fun getItem(i: Int) = all[i]
                override fun getItemId(i: Int) = all[i].getLong("sighting_id")
                override fun getView(i: Int, old: View?, parent: android.view.ViewGroup): View {
                    val row = old as? LinearLayout ?: LinearLayout(this@MainActivity).apply {
                        dp(16).let { setPadding(it, dp(8), it, dp(8)) }; gravity = android.view.Gravity.CENTER_VERTICAL
                        addView(ImageView(this@MainActivity).apply { scaleType = ImageView.ScaleType.CENTER_CROP }, LinearLayout.LayoutParams(dp(112), dp(84)))
                        addView(column(0).apply { setPadding(dp(12), 0, 0, 0) }, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
                    }
                    val g = all[i]; val sid = g.getLong("sighting_id")
                    val img = row.getChildAt(0) as ImageView; val info = row.getChildAt(1) as LinearLayout
                    info.removeAllViews()
                    text(name(g), 17f, info)
                    text(java.text.DateFormat.getDateInstance().format(java.util.Date(g.getLong("claimed_at") * 1000)), 13f, info)
                    button("Details", info) { vehicle(g.getString("vehicle_id")) }.apply { isFocusable = false }
                    img.tag = sid; img.contentDescription = name(g)
                    val cached = thumbs.get(sid)
                    img.setImageBitmap(cached)
                    if (cached == null) thumbWorker.execute {
                        if (img.tag != sid) return@execute // scrolled past before its turn came
                        val b = Images.load(File(photosDir, "$sid.jpg"), 256) ?: return@execute
                        ui.post { if (isDestroyed || at != screen) return@post; thumbs.put(sid, b); if (img.tag == sid) img.setImageBitmap(b) }
                    }
                    return row
                }
            })
        }
    }

    private fun achievement(k: String) = when {
        k == "first_catch" -> "First catch"
        k.startsWith("unique_") -> "${k.removePrefix("unique_")} different cars"
        k.startsWith("challenge:") -> "Complete set: ${k.substringAfterLast(':')}"
        else -> k
    }

    private fun goals() {
        clear("Goals")
        load({ net.arr("/v1/challenges").objects() to net.arr("/v1/achievements").objects() }) { (ch, ac) ->
            text("Achievements", 20f)
            if (ac.isEmpty()) text("None yet.")
            for (a in ac) text("🏆 " + achievement(a.getString("key")))
            for ((kind, title) in listOf("make" to "Manufacturers", "generation" to "Generations")) {
                text(title, 20f)
                for (c in ch.filter { it.getString("kind") == kind }) {
                    text("${c.getString("name")}  ${c.getInt("have")}/${c.getInt("total")}")
                    body.addView(ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply { max = c.getInt("total"); progress = c.getInt("have") })
                }
            }
        }
    }

    private fun friends() {
        clear("Friends")
        load({ net.arr("/v1/leaderboard").objects() to net.arr("/v1/friends").objects() }) { (top, fr) ->
            top.forEachIndexed { i, p -> text("${i + 1}. ${p.getString("username")} · level ${p.getInt("level")} · ${p.getInt("xp")} XP · ${p.getInt("unique_vehicles")} cars" + (p.str("region")?.let { " · " + label(it) } ?: "")) }
            for (f in fr.filter { !it.getBoolean("accepted") }) {
                val n = f.getString("username")
                if (f.getBoolean("incoming")) button("Accept $n") { load({ net.post("/v1/friends/$n/accept", JSONObject()) }) { friends() } }
                else text("Waiting for $n", 14f)
            }
            val who = field("Username", InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS)
            button("Add friend") { load({ net.post("/v1/friends", JSONObject().put("username", who.text.toString().trim())) }) { friends() } }
        }
    }

    private fun me() {
        clear("Me")
        load({ net.obj("/v1/me") to net.obj("/v1/about") }) { (m, a) ->
            text(m.getString("username"), 20f); text("Level ${m.getInt("level")} · ${m.getInt("xp")} XP · ${m.getInt("unique_vehicles")} cars")
            text("AutoDex ${version()} · experimental alpha · model ${a.str("model_version") ?: "unknown"} · ${a.optInt("classes")} cars", 13f)
            button("Report a problem (GitHub Issues)") { startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(ISSUES))) }
            region = m.str("region").orEmpty()
            text("Region", 18f).setPadding(0, dp(16), 0, 0)
            text("Sets the game tier of what you catch. It can change once a week. Your location is never sent.", 13f)
            val pick = regionPicker(region!!.ifEmpty { prefs.getString("region", "gcc")!! })
            if (!m.isNull("region_change_after")) {
                val next = m.getLong("region_change_after") * 1000
                if (next > System.currentTimeMillis()) text("Next change possible: " + java.text.DateFormat.getDateInstance().format(java.util.Date(next)), 13f)
            }
            button("Save region") { b ->
                val r = REGIONS[pick.selectedItemPosition].first
                b.isEnabled = false
                load({ net.put("/v1/me/region", JSONObject().put("region", r)) }, { b.isEnabled = true }) { region = r; prefs.edit().putString("region", r).apply(); toast("Region saved"); me() }
            }
            text("Account", 18f).setPadding(0, dp(16), 0, 0)
            button("Change password") { password() }
            a.str("donation_url")?.takeIf { it.startsWith("https://") }?.let { url -> button("Support the developer (optional)") { startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))) } }
            button("Log out") {
                val warn = Policy.logoutWarning(shots.size, photosDir.listFiles()?.count { it.name.endsWith(".jpg") && !it.name.startsWith("new-") } ?: 0)
                if (warn == null) signOut()
                else AlertDialog.Builder(this).setMessage(warn).setNegativeButton("Cancel", null).setPositiveButton("Log out") { _, _ -> signOut() }.show()
            }
            button("Sign out everywhere") {
                AlertDialog.Builder(this).setMessage("End every session of this account, on all phones?").setNegativeButton("Cancel", null)
                    .setPositiveButton("Sign out everywhere") { _, _ -> load({ net.post("/v1/auth/logout-all", JSONObject()) }) { tokens.clear(); region = null; wipeLocal(); login() } }.show()
            }
            button("Delete account") {
                // The password is asked for again, so someone holding only an unlocked phone or a copied session cannot do this.
                val pw = EditText(this).apply { hint = "Password"; inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD }
                AlertDialog.Builder(this).setMessage("Delete your account, garage and XP for good?").setView(pw).setNegativeButton("Cancel", null)
                    .setPositiveButton("Delete") { _, _ ->
                        val q = JSONObject().put("password", pw.text.toString())
                        load({ net.delete("/v1/me", q) }) { tokens.clear(); region = null; wipeLocal(); login() }
                    }.show()
            }
        }
    }

    /** Changing the password signs out every other phone, including any that should not have had the account. */
    private fun password() {
        clear("Change password")
        val old = field("Current password", InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD)
        val new = field("New password (10+ characters)", InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD)
        text("Every other device signed in to this account will be signed out.", 13f)
        button("Change password") { b ->
            b.isEnabled = false
            val q = JSONObject().put("password", old.text.toString()).put("new_password", new.text.toString())
            load({ net.post("/v1/auth/password", q)!!.getString("token") }, { b.isEnabled = true }) { tokens.set(it); toast("Password changed"); me() }
        }
    }

    /** The detector misses some plates and looks for no faces, so sharing needs an explicit confirmation. */
    private fun card(sid: Long, title: String, sub: String, tier: Int) {
        clear("Discovery card")
        val photo: Bitmap = Images.load(File(photosDir, "$sid.jpg"), 1280) ?: return text("The photo is no longer on this phone.").let { }
        text(if (autoHidden) "Number plates we found are covered. Tap any we missed, and faces, to hide them." else "Tap number plates and faces to hide them.")
        val v = ImageView(this).apply { setImageBitmap(photo); adjustViewBounds = true; contentDescription = "Photo; tap an area to hide it" }
        v.setOnTouchListener { _, e ->
            if (e.action == MotionEvent.ACTION_UP) { Images.hide(photo, (e.x * photo.width / v.width).toInt(), (e.y * photo.height / v.height).toInt()); v.invalidate(); v.performClick() }
            true
        }
        body.addView(v, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        button("Share") {
            AlertDialog.Builder(this).setMessage("Are all number plates and faces hidden?").setNegativeButton("Not yet", null).setPositiveButton("Yes, share") { _, _ ->
                load({ File(Files.dir(this), "card.jpg").also { f -> f.outputStream().use { Images.card(photo, title, sub, tier).compress(Bitmap.CompressFormat.JPEG, 90, it) } } }) { f ->
                    val i = Intent(Intent.ACTION_SEND).setType("image/jpeg").putExtra(Intent.EXTRA_STREAM, Files.uri(f)).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    i.clipData = ClipData.newRawUri("", Files.uri(f))
                    startActivity(Intent.createChooser(i, "Share card"))
                }
            }.show()
        }
    }
}
