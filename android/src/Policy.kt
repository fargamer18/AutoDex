package app.autodex

/** Security decisions with no Android dependency, so they are unit-tested on a plain JVM (android/test/PolicyTest.kt). */
object Policy {
    /** HTTPS anywhere; plain HTTP only to this device or to the development build's own address. The host is parsed, so
     *  "http://127.0.0.1.example.com" or "https://good@evil" are not mistaken for something else. */
    /** [release]: tester builds allow HTTPS only, not even plain HTTP to the phone itself. */
    fun allowedServer(s: String, devServer: String, release: Boolean = false): Boolean {
        val u = try { java.net.URI(s) } catch (_: Exception) { return false }
        if (u.host.isNullOrEmpty() || u.rawUserInfo != null || u.rawQuery != null || u.rawFragment != null) return false
        return u.scheme == "https" || (!release && u.scheme == "http" && (u.host == "127.0.0.1" || (devServer.isNotEmpty() && s == devServer)))
    }

    /** Why a shared photo is refused, or null to accept it. Any app can send the share intent: a file:// path or our own
     *  provider would make AutoDex read, and upload, a file from its private storage. */
    fun refuseShare(scheme: String?, authority: String?, loggedIn: Boolean): String? = when {
        scheme != "content" || authority == OWN_AUTHORITY -> "That photo cannot be opened"
        !loggedIn -> "Log in first, then share the photo again"
        else -> null
    }
    const val OWN_AUTHORITY = "app.autodex.files"

    /** Photos stored for one account are removed when a different account signs in on this phone. */
    fun otherAccount(owner: String?, user: String) = owner != null && !owner.equals(user, ignoreCase = true)

    /** The logout warning, or null when nothing would be lost. */
    fun logoutWarning(unidentified: Int, garagePhotos: Int): String? {
        if (unidentified == 0 && garagePhotos == 0) return null
        val parts = listOfNotNull(
            if (unidentified > 0) "$unidentified photo${if (unidentified == 1) "" else "s"} not yet identified (never sent, so not caught)" else null,
            if (garagePhotos > 0) "$garagePhotos garage photo${if (garagePhotos == 1) "" else "s"} kept on this phone" else null)
        return "Logging out deletes " + parts.joinToString(" and ") + " from AutoDex. Your catches and XP stay on the server. " +
            "Photos in your gallery are not touched, but ones taken with AutoDex's camera exist only here."
    }
}
