package app.autodex

import android.app.AlertDialog
import android.content.Intent
import android.net.Uri
import android.text.InputType
import android.view.View
import android.widget.EditText
import org.json.JSONObject

/** Signing in and the Me screen: region, password, logout, sign out everywhere, account deletion. */
class Account(app: MainActivity) : Screens(app) {
    private val prefs get() = session.prefs

    fun version(): String = app.packageManager.getPackageInfo(app.packageName, 0).let { "${it.versionName} (${it.longVersionCode})" }

    fun login() {
        clear("AutoDex", home = true); ui.tabs.visibility = View.GONE
        val server = field("Server, e.g. https://autodex.example", InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI, session.server().ifEmpty { session.devServer })
        if (session.devServer.isNotEmpty()) text("Development build: plain HTTP is allowed to ${session.devServer} only.", 13f)
        val user = field("Username", InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS)
        val pass = field("Password (10+ characters)", InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD)
        val invite = field("Invitation code (new accounts, if the server asks)", InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS)
        fun go(path: String) {
            val s = server.text.toString().trim().trimEnd('/')
            if (!session.allowedServer(s)) return toast("The server address must start with https://")
            prefs.edit().putString("server", s).apply()
            val q = JSONObject().put("username", user.text.toString().trim()).put("password", pass.text.toString())
            if (path.endsWith("register") && invite.text.isNotBlank()) q.put("invite", invite.text.toString().trim())
            val name = user.text.toString().trim()
            load({ net.post(path, q)!!.getString("token") }) {
                // Photos left by another account (e.g. after its session expired) are not shown to, or kept for, this one.
                if (Policy.otherAccount(prefs.getString("photos_owner", null), name)) app.wipeLocal()
                prefs.edit().putString("photos_owner", name).apply()
                session.tokens.set(it); session.region = null; app.spotting.spot()
            }
        }
        button("Log in") { go("/v1/auth/login") }
        button("Create account") { go("/v1/auth/register") }
        text("No email is collected, so a lost password cannot be recovered.", 13f)
        text("Experimental alpha for invited testers · version ${version()}", 13f).setTextColor(WARN)
    }

    fun me() {
        clear("Me")
        load({ net.obj("/v1/me") to net.obj("/v1/about") }) { (m, a) ->
            text(m.getString("username"), 20f); text("Level ${m.getInt("level")} · ${m.getInt("xp")} XP · ${m.getInt("unique_vehicles")} cars")
            text("AutoDex ${version()} · experimental alpha · model ${a.str("model_version") ?: "unknown"} · ${a.optInt("classes")} cars", 13f)
            button("Report a problem (GitHub Issues)") { app.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(ISSUES))) }
            val region = m.str("region").orEmpty().also { session.region = it }
            text("Region", 18f).setPadding(0, dp(16), 0, 0)
            text("Sets the game tier of what you catch. It can change once a week. Your location is never sent.", 13f)
            val pick = ui.regionPicker(region.ifEmpty { prefs.getString("region", "gcc")!! })
            if (!m.isNull("region_change_after")) {
                val next = m.getLong("region_change_after") * 1000
                if (next > System.currentTimeMillis()) text("Next change possible: " + java.text.DateFormat.getDateInstance().format(java.util.Date(next)), 13f)
            }
            button("Save region") { b ->
                val r = REGIONS[pick.selectedItemPosition].first
                b.isEnabled = false
                load({ net.put("/v1/me/region", JSONObject().put("region", r)) }, { b.isEnabled = true }) { session.region = r; prefs.edit().putString("region", r).apply(); toast("Region saved"); me() }
            }
            text("Account", 18f).setPadding(0, dp(16), 0, 0)
            button("Change password") { password() }
            a.str("donation_url")?.takeIf { it.startsWith("https://") }?.let { url -> button("Support the developer (optional)") { app.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))) } }
            button("Log out") {
                val warn = Policy.logoutWarning(session.shots.size, session.photosDir.listFiles()?.count { it.name.endsWith(".jpg") && !it.name.startsWith("new-") } ?: 0)
                if (warn == null) app.signOut()
                else AlertDialog.Builder(app).setMessage(warn).setNegativeButton("Cancel", null).setPositiveButton("Log out") { _, _ -> app.signOut() }.show()
            }
            button("Sign out everywhere") {
                AlertDialog.Builder(app).setMessage("End every session of this account, on all phones?").setNegativeButton("Cancel", null)
                    .setPositiveButton("Sign out everywhere") { _, _ -> load({ net.post("/v1/auth/logout-all", JSONObject()) }) { app.forget(); login() } }.show()
            }
            button("Delete account") {
                // The password is asked for again, so someone holding only an unlocked phone or a copied session cannot do this.
                val pw = EditText(app).apply { hint = "Password"; inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD }
                AlertDialog.Builder(app).setMessage("Delete your account, garage and XP for good?").setView(pw).setNegativeButton("Cancel", null)
                    .setPositiveButton("Delete") { _, _ ->
                        val q = JSONObject().put("password", pw.text.toString())
                        load({ net.delete("/v1/me", q) }) { app.forget(); login() }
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
            load({ net.post("/v1/auth/password", q)!!.getString("token") }, { b.isEnabled = true }) { session.tokens.set(it); toast("Password changed"); me() }
        }
    }
}
