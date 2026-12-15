package app.autodex

import android.content.Intent
import android.net.Uri
import android.text.InputType
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ProgressBar
import org.json.JSONObject

/** Up to this many vehicles the Pokédex lists them all, grouped by make; past it, makes open one at a time. */
private const val FLAT_DEX = 200
private const val DEX_PAGE = 200

/** The Pokédex (catalogue by make, search, paged make lists) and the vehicle page. Only some cars can be recognised from
 *  a photo; the rest are browse-only catalogue entries and are labelled as such. */
class Dex(app: MainActivity) : Screens(app) {
    /** Grouped by manufacturer with progress per make. A small catalogue is listed whole; a large one opens make by make. */
    fun pokedex() {
        clear("Pokédex")
        search(null)
        load({
            val makes = net.arr("/v1/pokedex/makes").objects()
            makes to (if (makes.sumOf { it.getInt("total") } <= FLAT_DEX) net.arr("/v1/pokedex?limit=$FLAT_DEX").objects() else null)
        }) { (makes, all) ->
            val total = makes.sumOf { it.getInt("total") }; val rec = makes.sumOf { it.optInt("recognisable") }
            text("${makes.sumOf { it.getInt("caught") }} of $total caught · $rec can be recognised from photos")
            for (m in makes) {
                val make = m.getString("make")
                val extra = listOfNotNull(m.str("origin"), m.optInt("recognisable").takeIf { it > 0 }?.let { "$it recognisable" }).joinToString(" · ")
                val head = text("$make  ${m.getInt("caught")}/${m.getInt("total")}" + (if (extra.isEmpty()) "" else "\n$extra"), 18f).apply { setPadding(0, dp(14), 0, dp(2)) }
                body.addView(ProgressBar(app, null, android.R.attr.progressBarStyleHorizontal).apply { max = m.getInt("total"); progress = m.getInt("caught") })
                if (all != null) all.filter { it.getString("make") == make }.forEach { row(it) }
                else head.apply { minHeight = dp(44); setOnClickListener { makePage(make) } }
            }
        }
    }

    /** Search box over the whole catalogue (or one make), results open the vehicle page. */
    private fun search(make: String?) {
        val row = LinearLayout(app).apply { orientation = LinearLayout.HORIZONTAL }
        body.addView(row)
        val find = EditText(app).apply { hint = if (make == null) "Search all cars" else "Search $make"; isSingleLine = true
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS }
        row.addView(find, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
        val hits = column(0)
        row.addView(Button(app).apply { text = "Search"; isAllCaps = false; setOnClickListener {
            val q = find.text.toString().trim()
            if (q.isEmpty()) return@setOnClickListener
            hits.removeAllViews()
            load({ net.arr("/v1/vehicles?q=" + Uri.encode(q) + (make?.let { "&make=" + Uri.encode(it) } ?: "")).objects() }) { found ->
                if (found.isEmpty()) text("No match.", 14f, hits)
                for (v in found) text(vehicleName(v) + "  " + vehicleYears(v) + (if (v.optBoolean("recognisable")) "" else "  · not recognisable yet"), 15f, hits)
                    .apply { minHeight = dp(44); setOnClickListener { vehicle(v.getString("id")) } }
            }
        } })
        body.addView(hits)
    }

    private fun row(v: JSONObject, into: LinearLayout = body) {
        val n = v.getInt("times_caught")
        val tag = if (v.optBoolean("recognisable", true)) "" else "  · not recognisable yet"
        text((if (n > 0) "● " else "○ ") + vehicleName(v) + (if (n > 1) " ×$n" else "") + tag, into = into).apply { if (n == 0) alpha = .55f; minHeight = dp(44); setOnClickListener { vehicle(v.getString("id")) } }
    }

    /** One manufacturer, in pages of DEX_PAGE: the server pages by the last id it sent. */
    private fun makePage(make: String) {
        clear(make)
        search(make)
        val list = column(0).also { body.addView(it) }
        fun page(after: String?) {
            load({ net.arr("/v1/pokedex?make=" + Uri.encode(make) + "&limit=$DEX_PAGE" + (after?.let { "&after=" + Uri.encode(it) } ?: "")).objects() }) { got ->
                got.forEach { row(it, list) }
                if (got.size == DEX_PAGE) button("Show more", list) { b -> list.removeView(b); page(got.last().getString("id")) }
            }
        }
        page(null)
    }

    fun vehicle(id: String) {
        clear("")
        load({ net.obj("/v1/vehicles/$id") }) { v ->
            text(vehicleName(v), 22f); text(listOf(vehicleYears(v), v.getString("body"), v.str("origin") ?: "").filter { it.isNotBlank() }.joinToString(" · "))
            if (!v.optBoolean("recognisable", true)) text("Not recognisable from photos yet. This is a catalogue entry" +
                (if (v.optString("catalogue_source") == "wikidata") " from Wikidata" else "") + ": you can choose it when you correct a result.", 14f).setTextColor(WARN)
            v.optJSONArray("aliases")?.let { a -> if (a.length() > 0) text("Also known as: " + (0 until a.length()).joinToString { a.getString(it) }, 14f) }
            for (r in v.getJSONArray("rarity").objects()) text((REGIONS.find { it.first == r.getString("region") }?.second?.takeIf { r.getString("region") != "global" } ?: "Worldwide") + ": " + Images.TIER_NAMES[r.getInt("tier") - 1])
            text("Game tiers are our own choice, not registration figures.", 13f)
            val specs = v.getJSONArray("specs").objects()
            if (specs.isEmpty()) text("No verified specifications yet.", 14f)
            for (s in specs) text("${s.getString("key")}: ${s.getString("value")}\nSource: ${s.getString("source")}", 14f)
            val e = v.getJSONArray("variants").objects(); if (e.isNotEmpty()) text("Special editions: " + e.joinToString { it.getString("name") })
            v.optJSONArray("related")?.objects()?.forEach { r -> text("Based on: " + vehicleName(r), 14f).apply { minHeight = dp(44); setOnClickListener { vehicle(r.getString("id")) } } }
            v.str("wikidata")?.takeIf { it.startsWith("https://www.wikidata.org/") }?.let { url -> button("Wikidata entry (CC0)") { app.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))) } }
        }
    }
}
