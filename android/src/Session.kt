package app.autodex

import android.app.Activity
import android.content.Context
import android.content.SharedPreferences
import org.json.JSONObject
import java.io.File
import java.util.concurrent.Executor

/** The account on this phone: the server address, the encrypted session token, the account's region, and the photos it
 *  left here. Signing out removes AutoDex's own copies; the gallery and the server are untouched.
 *  Created in MainActivity.onCreate, once the Activity has its context. */
class Session(private val a: Activity) {
    val prefs: SharedPreferences = a.getSharedPreferences("autodex", Context.MODE_PRIVATE)
    val tokens = SecretStore(prefs, "token")
    /** A session whose logout did not reach the server (offline). Revoked at the next chance, then forgotten. */
    private val revoke = SecretStore(prefs, "revoke")
    val net = Net(::server, tokens::get)
    val devServer: String = a.getString(R.string.dev_server)
    private val release = a.resources.getBoolean(R.bool.release)
    /** The account's region as the server has it; null until known, "" when the account has none yet. */
    var region: String? = null
    /** Photos taken or picked for the next identification (at most MAX_PHOTOS), plates not yet hidden. */
    val shots = ArrayList<File>()
    val photosDir = File(a.filesDir, "photos").apply { mkdirs() }

    /** In a development build a saved plain-HTTP LAN address follows the build's address, so a new PC address needs no typing. */
    fun server(): String {
        val s = prefs.getString("server", "")!!
        return if (devServer.isNotEmpty() && s.startsWith("http://") && host(s) != "127.0.0.1") devServer else s
    }

    private fun host(s: String): String? = try { java.net.URI(s).host } catch (_: Exception) { null }

    /** HTTPS anywhere; plain HTTP only to this device or to the development build's own address. The host is parsed, so
     *  "http://127.0.0.1.example.com" or "https://good@evil" are not mistaken for something else. */
    fun allowedServer(s: String) = Policy.allowedServer(s, devServer, release)

    /** Everything this account left on the phone: garage photos, shots not yet identified, shared files.
     *  Only AutoDex's own copies; the gallery and the server are untouched. */
    fun wipeLocal() {
        shots.clear()
        photosDir.listFiles()?.forEach { it.delete() }
        Files.dir(a).listFiles()?.forEach { it.delete() }
        prefs.edit().remove("photos_owner").remove("region").apply()
    }

    /** The account is gone here (deleted, or every session ended): forget the token and the local data. */
    fun forget() { tokens.clear(); region = null; wipeLocal() }

    /** Sign out here; the server session is revoked now if possible, otherwise at the next start or login. */
    fun signOut(worker: Executor) {
        val t = tokens.get()
        forget()
        if (t != null) { revoke.set(t); revokePending(worker) }
    }

    fun revokePending(worker: Executor) {
        val t = revoke.get() ?: return
        worker.execute {
            val r = runCatching { Net({ server() }, { t }).post("/v1/auth/logout", JSONObject()) }
            // Done when the server answered at all: 204, or 401 because the session had already ended.
            if (r.isSuccess || (r.exceptionOrNull() as? ApiError)?.code == 401) revoke.clear()
        }
    }
}
