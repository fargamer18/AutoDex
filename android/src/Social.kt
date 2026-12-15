package app.autodex

import android.text.InputType
import android.widget.ProgressBar
import org.json.JSONObject

/** Goals (achievements and collection sets) and Friends (leaderboard and requests). Everything shown is decided by the
 *  server; the app only displays it. */
class Social(app: MainActivity) : Screens(app) {
    fun goals() {
        clear("Goals")
        load({ net.arr("/v1/challenges").objects() to net.arr("/v1/achievements").objects() }) { (ch, ac) ->
            text("Achievements", 20f)
            if (ac.isEmpty()) text("None yet.")
            for (a in ac) text("🏆 " + achievementName(a.getString("key")))
            if (ch.isEmpty()) text("Sets appear here once you catch a car of that make.", 14f)
            for ((kind, title) in listOf("make" to "Manufacturers", "generation" to "Generations")) {
                text(title, 20f)
                for (c in ch.filter { it.getString("kind") == kind }) {
                    text("${c.getString("name")}  ${c.getInt("have")}/${c.getInt("total")}")
                    body.addView(ProgressBar(app, null, android.R.attr.progressBarStyleHorizontal).apply { max = c.getInt("total"); progress = c.getInt("have") })
                }
            }
        }
    }

    fun friends() {
        clear("Friends")
        load({ net.arr("/v1/leaderboard").objects() to net.arr("/v1/friends").objects() }) { (top, fr) ->
            top.forEachIndexed { i, p -> text("${i + 1}. ${p.getString("username")} · level ${p.getInt("level")} · ${p.getInt("xp")} XP · ${p.getInt("unique_vehicles")} cars" + (p.str("region")?.let { " · " + regionLabel(it) } ?: "")) }
            for (f in fr.filter { !it.getBoolean("accepted") }) {
                val n = f.getString("username")
                if (f.getBoolean("incoming")) button("Accept $n") { load({ net.post("/v1/friends/$n/accept", JSONObject()) }) { friends() } }
                else text("Waiting for $n", 14f)
            }
            val who = field("Username", InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS)
            button("Add friend") { load({ net.post("/v1/friends", JSONObject().put("username", who.text.toString().trim())) }) { friends() } }
        }
    }
}
