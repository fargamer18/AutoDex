package app.autodex

import android.graphics.Bitmap
import android.util.LruCache
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.BaseAdapter
import android.widget.ImageView
import android.widget.LinearLayout
import java.io.File
import java.util.concurrent.Executors

/** The garage: every claimed car, newest first, with the photo kept on this phone. */
class Garage(app: MainActivity) : Screens(app) {
    /** Thumbnails, bounded by bytes. Only rows on screen ask for one, so memory does not grow with the garage. */
    private val thumbs = object : LruCache<Long, Bitmap>(12 shl 20) { override fun sizeOf(k: Long, b: Bitmap) = b.byteCount }
    private val thumbWorker = Executors.newSingleThreadExecutor()

    fun dropThumbnails() = thumbs.evictAll()
    fun close() { thumbWorker.shutdownNow(); thumbs.evictAll() }

    /** A recycled list with small thumbnails decoded on demand. It used to decode every photo at 700 px up front:
     *  with the server's 500-entry page that is several hundred MB, far past the app's heap. */
    fun garage() {
        clear("Garage")
        load({ net.arr("/v1/garage").objects() }) { all ->
            if (all.isEmpty()) return@load text("Nothing here yet. Go and spot something!").let { }
            val at = ui.screen
            ui.showList("Garage", object : BaseAdapter() {
                override fun getCount() = all.size
                override fun getItem(i: Int) = all[i]
                override fun getItemId(i: Int) = all[i].getLong("sighting_id")
                override fun getView(i: Int, old: View?, parent: ViewGroup): View {
                    val row = old as? LinearLayout ?: LinearLayout(app).apply {
                        dp(16).let { setPadding(it, dp(8), it, dp(8)) }; gravity = Gravity.CENTER_VERTICAL
                        addView(ImageView(app).apply { scaleType = ImageView.ScaleType.CENTER_CROP }, LinearLayout.LayoutParams(dp(112), dp(84)))
                        addView(column(0).apply { setPadding(dp(12), 0, 0, 0) }, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
                    }
                    val g = all[i]; val sid = g.getLong("sighting_id")
                    val img = row.getChildAt(0) as ImageView; val info = row.getChildAt(1) as LinearLayout
                    info.removeAllViews()
                    text(vehicleName(g), 17f, info)
                    text(java.text.DateFormat.getDateInstance().format(java.util.Date(g.getLong("claimed_at") * 1000)), 13f, info)
                    button("Details", info) { app.dex.vehicle(g.getString("vehicle_id")) }.apply { isFocusable = false }
                    img.tag = sid; img.contentDescription = vehicleName(g)
                    val cached = thumbs.get(sid)
                    img.setImageBitmap(cached)
                    if (cached == null) thumbWorker.execute {
                        if (img.tag != sid) return@execute // scrolled past before its turn came
                        val b = Images.load(File(session.photosDir, "$sid.jpg"), 256) ?: return@execute
                        ui.main.post { if (app.isDestroyed || at != ui.screen) return@post; thumbs.put(sid, b); if (img.tag == sid) img.setImageBitmap(b) }
                    }
                    return row
                }
            })
        }
    }
}
