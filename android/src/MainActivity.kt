package app.autodex

import android.app.Activity
import android.content.Intent
import android.content.res.Configuration
import android.net.Uri
import android.os.Bundle
import android.os.SystemClock
import android.view.WindowInsetsController
import android.widget.Button
import android.widget.LinearLayout
import android.window.OnBackInvokedCallback
import android.window.OnBackInvokedDispatcher
import java.io.File

/** The one Activity: window, tab bar, Back, incoming photos (camera, gallery, share) and the lifecycle. The screens live
 *  in their own files by area: Spotting (catch flow and cards), Dex (Pokédex, vehicle page), Garage, Social (goals,
 *  friends), Account (login, Me). Ui is the shared screen scaffold; Session holds the account and its local data. */
class MainActivity : Activity() {
    lateinit var session: Session; private set
    lateinit var ui: Ui; private set
    lateinit var spotting: Spotting; private set
    lateinit var dex: Dex; private set
    lateinit var garage: Garage; private set
    private lateinit var social: Social
    private lateinit var account: Account
    private val back = OnBackInvokedCallback { spotting.spot() }

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        session = Session(this)
        val shots = session.shots
        state?.getStringArrayList("shots")?.mapTo(shots) { File(it) }
        // A capture left behind by a crash still holds the camera's EXIF. Keep it only while the camera is in front.
        // The same goes for shots that were never identified: their plates are not hidden yet.
        if (state == null) { Files.dir(this).listFiles()?.forEach { it.delete() }; session.photosDir.listFiles { f -> f.name.startsWith("new-") }?.forEach { it.delete() } }
        spotting = Spotting(this); dex = Dex(this); garage = Garage(this); social = Social(this); account = Account(this)
        ui = Ui(this, session).apply {
            onScreen = { home -> backToSpot(!home) }
            onListClosed = { garage.dropThumbnails() }
            onSessionEnded = { account.login() }
        }
        setContentView(ui.root)
        val light = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS or WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS
        val night = resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK == Configuration.UI_MODE_NIGHT_YES
        window.insetsController?.setSystemBarsAppearance(if (night) 0 else light, light)
        for ((i, n) in listOf("Spot", "Pokédex", "Garage", "Goals", "Friends", "Me").withIndex())
            ui.tabs.addView(Button(this, null, android.R.attr.borderlessButtonStyle).apply { text = n; isAllCaps = false; textSize = 12f; maxLines = 1; minWidth = 0; minimumWidth = 0; setPadding(0, 0, 0, 0); setOnClickListener { tab(i) } }, LinearLayout.LayoutParams(0, ui.dp(48), 1f))
        if (session.tokens.get() == null) account.login() else spotting.spot()
        session.revokePending(ui.worker)
        if (state == null) shared(intent)
    }

    private fun tab(i: Int) = when (i) { 0 -> spotting.spot(); 1 -> dex.pokedex(); 2 -> garage.garage(); 3 -> social.goals(); 4 -> social.friends(); else -> account.me() }

    override fun onNewIntent(i: Intent) { super.onNewIntent(i); setIntent(i); shared(i) }

    /** A photo shared from another app joins the current set, like one picked from the gallery. */
    private fun shared(i: Intent?) {
        if (i?.action != Intent.ACTION_SEND || session.shots.size >= MAX_PHOTOS) return
        val src = i.getParcelableExtra(Intent.EXTRA_STREAM, Uri::class.java) ?: return
        // Any app can send this intent. Only content from another app is taken: a file:// path or our own provider would
        // let it make AutoDex read, and upload, a file of its own choosing from AutoDex's private storage.
        Policy.refuseShare(src.scheme, src.authority, session.tokens.get() != null)?.let { return ui.toast(it) }
        spotting.add(src)
    }

    @Deprecated("The framework has no replacement without androidx")
    override fun onActivityResult(req: Int, res: Int, data: Intent?) {
        super.onActivityResult(req, res, data)
        if (res != RESULT_OK) return
        val src = if (req == CAMERA) Files.uri(File(Files.dir(this), "capture.jpg")) else data?.data ?: return
        if (req == CAMERA) perf("camera_roundtrip_ms", SystemClock.elapsedRealtime() - spotting.cameraAt)
        spotting.add(src)
    }

    /** Back returns to the Spot screen, and from there leaves the app. */
    private fun backToSpot(on: Boolean) {
        onBackInvokedDispatcher.unregisterOnBackInvokedCallback(back)
        if (on) onBackInvokedDispatcher.registerOnBackInvokedCallback(OnBackInvokedDispatcher.PRIORITY_DEFAULT, back)
    }

    /** Everything this account left on the phone (Session.wipeLocal) and the garage thumbnails in memory. */
    fun wipeLocal() { session.wipeLocal(); garage.dropThumbnails() }

    /** The account ended (deleted, or every session signed out): token and local data gone. */
    fun forget() { session.forget(); garage.dropThumbnails() }

    /** Sign out here; the server session is revoked now if possible, otherwise at the next start or login. */
    fun signOut() { session.signOut(ui.worker); garage.dropThumbnails(); account.login() }

    override fun onSaveInstanceState(o: Bundle) { super.onSaveInstanceState(o); o.putStringArrayList("shots", ArrayList(session.shots.map { it.path })) }
    override fun onDestroy() { ui.worker.shutdown(); garage.close(); super.onDestroy() }
}
