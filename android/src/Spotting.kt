package app.autodex

import android.app.AlertDialog
import android.content.ClipData
import android.content.Intent
import android.graphics.Bitmap
import android.net.Uri
import android.os.SystemClock
import android.provider.MediaStore
import android.text.InputType
import android.util.Log
import android.view.MotionEvent
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.ArrayAdapter
import android.widget.HorizontalScrollView
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.Spinner
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

const val CAMERA = 1
const val GALLERY = 2
const val MAX_PHOTOS = 4

/** Timings for bench scripts; no personal data. */
fun perf(k: String, ms: Long) = Log.i("AutoDexPerf", "$k=$ms")

/** The catch flow: take or pick photos, identify, choose the answer (or suggest a correction), add to the garage, and
 *  make a discovery card. Plates are covered before any photo is kept. */
class Spotting(app: MainActivity) : Screens(app) {
    private var autoHidden = false
    var cameraAt = 0L
        private set
    private var modelNote: String? = null
    private var cars = 0
    private var noteAsked = false
    private val shots get() = session.shots

    /** A photo from the camera, the gallery or another app's share: copied without its metadata, then shown on Spot. */
    fun add(src: Uri) {
        val dst = File(session.photosDir, "new-${System.nanoTime()}.jpg"); val t = SystemClock.elapsedRealtime()
        spot()
        load({ perf("sanitize_wait_ms", SystemClock.elapsedRealtime() - t); try { Images.sanitize(app, src, dst) } finally { File(Files.dir(app), "capture.jpg").delete() } }) {
            perf("sanitize_ms", SystemClock.elapsedRealtime() - t); shots.add(dst); spot()
        }
    }

    fun spot() {
        clear("Spot a car", home = true)
        modelNote?.let { text("⚠ $it", 14f).setTextColor(WARN) }
        if (cars > 0) text("Experimental alpha · recognises $cars car models", 13f)
        if (modelNote == null && !noteAsked) { noteAsked = true; load({ net.obj("/v1/about") }) { a -> cars = a.optInt("classes"); modelNote = a.str("model_note"); if (cars > 0 || modelNote != null) spot() } }
        text("Take one to four photos of the same car from different angles.")
        val row = LinearLayout(app); body.addView(HorizontalScrollView(app).apply { addView(row) })
        for (f in shots) Images.load(f, 400)?.let { b -> row.addView(ImageView(app).apply { setImageBitmap(b); adjustViewBounds = true; contentDescription = "Photo"; setPadding(0, 0, dp(8), 0) }, LinearLayout.LayoutParams(WRAP_CONTENT, dp(130))) }
        if (shots.size < MAX_PHOTOS) {
            button("Take photo") {
                val i = Intent(MediaStore.ACTION_IMAGE_CAPTURE).putExtra(MediaStore.EXTRA_OUTPUT, Files.uri(File(Files.dir(app), "capture.jpg")))
                i.clipData = ClipData.newRawUri("", i.getParcelableExtra(MediaStore.EXTRA_OUTPUT, Uri::class.java))
                i.addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION or Intent.FLAG_GRANT_READ_URI_PERMISSION)
                try { cameraAt = SystemClock.elapsedRealtime(); app.startActivityForResult(i, CAMERA) } catch (_: android.content.ActivityNotFoundException) { toast("No camera app found") }
            }
            button("Choose from gallery") { app.startActivityForResult(Intent(Intent.ACTION_GET_CONTENT).setType("image/*").addCategory(Intent.CATEGORY_OPENABLE), GALLERY) }
        }
        if (shots.isEmpty()) return
        button("Start over") { shots.forEach { it.delete() }; shots.clear(); spot() }
        // The region is part of the account (it sets game tiers, and changes at most once a week under Me).
        // Only an account without one is asked here.
        val known = session.region
        var pick: Spinner? = null
        if (known.isNullOrEmpty()) { text("Region (sets the game tier, can change once a week; your location is never sent)", 13f); pick = ui.regionPicker(session.prefs.getString("region", "gcc")!!) }
        else text("Region: ${regionLabel(known)} · change it under Me", 13f)
        if (known == null) load({ net.obj("/v1/me").str("region").orEmpty() }) { session.region = it; if (it.isNotEmpty()) spot() }
        button("Identify") { b ->
            b.isEnabled = false
            val r = pick?.let { REGIONS[it.selectedItemPosition].first }?.also { session.prefs.edit().putString("region", it).apply() }
            val send = shots.toList()
            val t0 = SystemClock.elapsedRealtime()
            load({
                val a = net.identify(send, r.takeIf { session.region.isNullOrEmpty() })
                if (r != null) session.region = r
                perf("identify_ms", SystemClock.elapsedRealtime() - t0)
                // Plates go before anything is kept; the server has its answer already.
                a.optJSONArray("plates")?.let { for (i in send.indices) Images.hidePlates(send[i], boxes(it.getJSONArray(i))) }
                a
            }, { b.isEnabled = true }) { autoHidden = !it.isNull("plates"); result(it) }
        }
    }

    private fun boxes(a: JSONArray) = List(a.length()) { i -> a.getJSONArray(i).let { q -> FloatArray(4) { q.getDouble(it).toFloat() } } }

    private fun result(r: JSONObject) {
        val sid = r.getLong("sighting_id"); val known = r.getBoolean("known"); val preds = r.getJSONArray("predictions").objects()
        clear(if (known) "Is it one of these?" else "Not recognised")
        if (r.optBoolean("development")) text("⚠ Development model: these answers are not a real identification.", 14f).setTextColor(WARN)
        if (!known) text("This does not look enough like any car AutoDex knows. You can tell us what it is.")
        else for (p in preds) button("${vehicleName(p)}  ${vehicleYears(p)}\n${(p.getDouble("confidence") * 100).toInt()}% confident") { claim(sid, p) }
        button(if (known) "None of these" else "Suggest the right car") { correct(sid) }
    }

    private fun claim(sid: Long, p: JSONObject) {
        val vid = p.getString("vehicle_id")
        clear(vehicleName(p))
        load({ net.obj("/v1/vehicles/$vid") }) { v ->
            val variants = v.getJSONArray("variants").objects()
            val pick = Spinner(app).apply { adapter = ArrayAdapter(app, android.R.layout.simple_spinner_dropdown_item, listOf("Standard model") + variants.map { it.getString("name") }) }
            if (variants.isNotEmpty()) { text("Special edition?"); body.addView(pick) }
            button("Add to garage") { b ->
                b.isEnabled = false
                val q = JSONObject().put("vehicle_id", vid)
                if (pick.selectedItemPosition > 0) q.put("variant_id", variants[pick.selectedItemPosition - 1].getString("id"))
                load({ net.post("/v1/sightings/$sid/claim", q)!! }, { b.isEnabled = true }) { c ->
                    keepPhoto(sid)
                    clear(if (c.getBoolean("first_catch")) "New catch!" else "Caught again")
                    val tier = c.getInt("tier")
                    text(vehicleName(p), 20f); text("Game tier: " + Images.TIER_NAMES[tier - 1]).setTextColor(Images.TIER_COLORS[tier - 1])
                    text("+${c.getInt("xp_awarded")} XP · level ${c.getInt("level")}")
                    if (c.optBoolean("development")) text("⚠ Development model: test entry, no XP or achievements.", 14f).setTextColor(WARN)
                    val won = c.getJSONArray("new_achievements")
                    for (i in 0 until won.length()) text("🏆 " + achievementName(won.getString(i)))
                    button("Make a discovery card") { card(sid, vehicleName(p), vehicleYears(p), tier) }
                    button("Spot another") { spot() }
                }
            }
        }
    }

    /** The first photo stays on this phone for the garage and card; the others are deleted. */
    private fun keepPhoto(sid: Long) { shots.firstOrNull()?.renameTo(File(session.photosDir, "$sid.jpg")); shots.drop(1).forEach { it.delete() }; shots.clear() }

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
                for (v in found) button("${vehicleName(v)}  ${vehicleYears(v)}", hits) { chosen = v; picked.text = "Chosen: ${vehicleName(v)}"; hits.removeAllViews() }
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

    /** The detector misses some plates and looks for no faces, so sharing needs an explicit confirmation. */
    private fun card(sid: Long, title: String, sub: String, tier: Int) {
        clear("Discovery card")
        val photo: Bitmap = Images.load(File(session.photosDir, "$sid.jpg"), 1280) ?: return text("The photo is no longer on this phone.").let { }
        text(if (autoHidden) "Number plates we found are covered. Tap any we missed, and faces, to hide them." else "Tap number plates and faces to hide them.")
        val v = ImageView(app).apply { setImageBitmap(photo); adjustViewBounds = true; contentDescription = "Photo; tap an area to hide it" }
        v.setOnTouchListener { _, e ->
            if (e.action == MotionEvent.ACTION_UP) { Images.hide(photo, (e.x * photo.width / v.width).toInt(), (e.y * photo.height / v.height).toInt()); v.invalidate(); v.performClick() }
            true
        }
        body.addView(v, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        button("Share") {
            AlertDialog.Builder(app).setMessage("Are all number plates and faces hidden?").setNegativeButton("Not yet", null).setPositiveButton("Yes, share") { _, _ ->
                load({ File(Files.dir(app), "card.jpg").also { f -> f.outputStream().use { Images.card(photo, title, sub, tier).compress(Bitmap.CompressFormat.JPEG, 90, it) } } }) { f ->
                    val i = Intent(Intent.ACTION_SEND).setType("image/jpeg").putExtra(Intent.EXTRA_STREAM, Files.uri(f)).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    i.clipData = ClipData.newRawUri("", Files.uri(f))
                    app.startActivity(Intent.createChooser(i, "Share card"))
                }
            }.show()
        }
    }
}
