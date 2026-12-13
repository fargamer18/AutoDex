import app.autodex.Policy

var failed = 0
fun check(what: String, ok: Boolean) { println((if (ok) "PASS " else "FAIL ") + what); if (!ok) failed++ }

fun main() {
    val dev = "http://10.0.2.2:8420"
    // Audit fix 13: parsed host, not a prefix.
    for (s in listOf("https://autodex.example", "https://autodex.example/api", "http://127.0.0.1:8420")) check("allowed: $s", Policy.allowedServer(s, ""))
    check("dev address allowed in a dev build", Policy.allowedServer(dev, dev))
    for (s in listOf("http://127.0.0.1.example.com", "http://127.0.0.1@evil.example", "https://good@evil.example", "http://autodex.example",
            "https://autodex.example?x=1", "https://autodex.example#f", "ftp://autodex.example", "https:///nohost", "", "not a url", "javascript:alert(1)",
            "http://10.0.2.2:8420", "http://10.0.2.2:8421"))
        check("refused: '$s'", !Policy.allowedServer(s, if (s == "http://10.0.2.2:8421") dev else ""))
    check("dev address refused in a release build", !Policy.allowedServer(dev, ""))
    check("release: https allowed", Policy.allowedServer("https://autodex.example", "", release = true))
    check("release: loopback http refused", !Policy.allowedServer("http://127.0.0.1:8420", "", release = true))
    // Audit fix 12: share intent.
    check("file:// refused", Policy.refuseShare("file", null, true) != null)
    check("own provider refused", Policy.refuseShare("content", Policy.OWN_AUTHORITY, true) != null)
    check("null scheme refused", Policy.refuseShare(null, null, true) != null)
    check("logged out refused", Policy.refuseShare("content", "com.android.providers.media.documents", false) != null)
    check("gallery content accepted", Policy.refuseShare("content", "com.android.providers.media.documents", true) == null)
    // Logout and account switch.
    check("same account, any case", !Policy.otherAccount("Alice", "alice"))
    check("other account", Policy.otherAccount("alice", "bob"))
    check("unknown owner", !Policy.otherAccount(null, "bob"))
    check("nothing to lose: no warning", Policy.logoutWarning(0, 0) == null)
    val w = Policy.logoutWarning(2, 1)!!
    check("warning counts both kinds", w.contains("2 photos not yet identified") && w.contains("1 garage photo kept"))
    check("warning says the gallery is untouched", w.contains("gallery are not touched"))
    println(if (failed == 0) "ALL PASS" else "$failed FAILED")
    kotlin.system.exitProcess(if (failed == 0) 0 else 1)
}
