package app.autodex

import org.json.JSONObject

/** Display text shared by several screens. No views and no state. */

val REGIONS = listOf("gcc" to "GCC", "europe" to "Europe", "north_america" to "North America", "asia_pacific" to "Asia-Pacific", "global" to "Elsewhere")

/** Bug reports go to GitHub Issues. */
const val ISSUES = "https://github.com/fargamer18/AutoDex/issues"

fun regionLabel(r: String) = REGIONS.find { it.first == r }?.second ?: r

fun vehicleName(v: JSONObject) = listOf(v.getString("make"), v.getString("model"), v.getString("generation")).filter { it.isNotBlank() }.distinct().joinToString(" ")

fun vehicleYears(v: JSONObject): String = if (v.isNull("year_from")) "" else "${v.getInt("year_from")}–${if (v.isNull("year_to")) "" else v.getInt("year_to")}"

fun achievementName(k: String) = when {
    k == "first_catch" -> "First catch"
    k.startsWith("unique_") -> "${k.removePrefix("unique_")} different cars"
    k.startsWith("challenge:") -> "Complete set: ${k.substringAfterLast(':')}"
    else -> k
}

/** Warning colour for alpha and development notices. */
const val WARN = 0xFFE65100.toInt()
