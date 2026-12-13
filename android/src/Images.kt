package app.autodex

import android.content.ContentProvider
import android.content.ContentValues
import android.content.Context
import android.database.Cursor
import android.database.MatrixCursor
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.ImageDecoder
import android.graphics.Paint
import android.graphics.Rect
import android.graphics.RectF
import android.graphics.Typeface
import android.net.Uri
import android.os.ParcelFileDescriptor
import android.provider.OpenableColumns
import java.io.File
import java.io.FileNotFoundException

object Images {
    /** Decode (ImageDecoder applies EXIF orientation), shrink, and re-encode. The new JPEG has no EXIF, so no GPS or device data. */
    fun sanitize(c: Context, src: Uri, dst: File, max: Int = 1280) {
        val t0 = android.os.SystemClock.elapsedRealtime()
        val bm = ImageDecoder.decodeBitmap(ImageDecoder.createSource(c.contentResolver, src)) { d, info, _ ->
            d.allocator = ImageDecoder.ALLOCATOR_SOFTWARE
            val k = max.toFloat() / maxOf(info.size.width, info.size.height)
            if (k < 1) d.setTargetSize((info.size.width * k).toInt().coerceAtLeast(1), (info.size.height * k).toInt().coerceAtLeast(1))
        }
        val t1 = android.os.SystemClock.elapsedRealtime()
        dst.outputStream().use { bm.compress(Bitmap.CompressFormat.JPEG, 88, it) }
        // Stage timings only (no image data): where the photo-preparation time goes.
        android.util.Log.i("AutoDexPerf", "sanitize_decode_ms=${t1 - t0} sanitize_encode_ms=${android.os.SystemClock.elapsedRealtime() - t1} sanitize_px=${bm.width}x${bm.height}")
        bm.recycle()
    }

    fun load(f: File, max: Int): Bitmap? = if (!f.exists()) null else try {
        ImageDecoder.decodeBitmap(ImageDecoder.createSource(f)) { d, info, _ ->
            d.allocator = ImageDecoder.ALLOCATOR_SOFTWARE
            d.isMutableRequired = true
            val k = max.toFloat() / maxOf(info.size.width, info.size.height)
            if (k < 1) d.setTargetSize((info.size.width * k).toInt().coerceAtLeast(1), (info.size.height * k).toInt().coerceAtLeast(1))
        }
    } catch (_: Exception) { null }

    /** Cover an area with a solid block. Nothing of the original survives, unlike a blur. */
    fun hide(b: Bitmap, cx: Int, cy: Int) {
        val w = b.width / 10f; val h = b.width / 24f
        Canvas(b).drawRect(cx - w, cy - h, cx + w, cy + h, Paint().apply { color = Color.BLACK })
    }

    /** Cover plates found by the server in a stored photo, for good. Boxes are fractions of the photo. */
    fun hidePlates(f: File, boxes: List<FloatArray>) {
        if (boxes.isEmpty()) return
        val b = load(f, Int.MAX_VALUE) ?: return
        val c = Canvas(b); val p = Paint().apply { color = Color.BLACK }
        for (q in boxes) c.drawRect(q[0] * b.width, q[1] * b.height, q[2] * b.width, q[3] * b.height, p)
        val t = File(f.path + ".tmp")
        t.outputStream().use { b.compress(Bitmap.CompressFormat.JPEG, 88, it) }
        b.recycle()
        if (!t.renameTo(f)) f.delete()
    }

    fun card(photo: Bitmap, title: String, subtitle: String, tier: Int): Bitmap {
        val out = Bitmap.createBitmap(1080, 1350, Bitmap.Config.ARGB_8888)
        val c = Canvas(out); val p = Paint(Paint.ANTI_ALIAS_FLAG or Paint.FILTER_BITMAP_FLAG)
        c.drawColor(Color.rgb(18, 18, 20))
        val box = RectF(40f, 40f, 1040f, 1000f)
        val k = maxOf(box.width() / photo.width, box.height() / photo.height)
        val sw = (box.width() / k).toInt(); val sh = (box.height() / k).toInt()
        val sx = (photo.width - sw) / 2; val sy = (photo.height - sh) / 2
        c.drawBitmap(photo, Rect(sx, sy, sx + sw, sy + sh), box, p)
        p.color = TIER_COLORS[tier - 1]; c.drawRect(40f, 1000f, 1040f, 1016f, p)
        p.typeface = Typeface.DEFAULT_BOLD; p.textSize = 40f; c.drawText("GAME TIER: " + TIER_NAMES[tier - 1].uppercase(), 40f, 1085f, p)
        p.color = Color.WHITE; p.textSize = 72f
        while (p.measureText(title) > 1000f && p.textSize > 30f) p.textSize -= 2f
        c.drawText(title, 40f, 1180f, p)
        p.typeface = Typeface.DEFAULT; p.color = Color.LTGRAY; p.textSize = 44f; c.drawText(subtitle, 40f, 1250f, p)
        p.textSize = 32f; c.drawText("AutoDex", 40f, 1315f, p)
        return out
    }

    val TIER_NAMES = arrayOf("Common", "Uncommon", "Rare", "Epic", "Legendary")
    val TIER_COLORS = intArrayOf(0xFF9E9E9E.toInt(), 0xFF66BB6A.toInt(), 0xFF42A5F5.toInt(), 0xFFAB47BC.toInt(), 0xFFFFB300.toInt())
}

/** Hands single files in cache/shared to the camera and the share sheet. Stands in for androidx FileProvider. */
class Files : ContentProvider() {
    companion object {
        fun dir(c: Context) = File(c.cacheDir, "shared").apply { mkdirs() }
        fun uri(f: File): Uri = Uri.parse("content://app.autodex.files/" + f.name)
    }
    private fun file(u: Uri): File {
        val name = u.lastPathSegment ?: throw FileNotFoundException()
        val d = dir(context!!); val f = File(d, name)
        if (f.canonicalFile.parentFile != d.canonicalFile) throw FileNotFoundException()
        return f
    }
    override fun onCreate() = true
    override fun openFile(uri: Uri, mode: String): ParcelFileDescriptor = ParcelFileDescriptor.open(file(uri), ParcelFileDescriptor.parseMode(mode))
    override fun getType(uri: Uri) = "image/jpeg"
    override fun query(uri: Uri, p: Array<String>?, s: String?, a: Array<String>?, o: String?): Cursor {
        val f = file(uri)
        return MatrixCursor(arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE)).apply { addRow(arrayOf<Any>(f.name, f.length())) }
    }
    override fun insert(uri: Uri, v: ContentValues?): Uri? = null
    override fun update(uri: Uri, v: ContentValues?, s: String?, a: Array<String>?) = 0
    override fun delete(uri: Uri, s: String?, a: Array<String>?) = 0
}
