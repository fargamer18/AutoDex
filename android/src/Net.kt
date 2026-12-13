package app.autodex

import org.json.JSONArray
import org.json.JSONObject
import org.json.JSONTokener
import java.io.File
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

class ApiError(val code: Int, message: String) : Exception(message)

/** Larger answers are refused rather than buffered: the server address is user-entered, so the reply is untrusted. */
private const val MAX_RESPONSE = 4 shl 20

/** Blocking client. Call from the worker thread only. */
class Net(private val base: () -> String, private val token: () -> String?) {
    private fun open(method: String, path: String): HttpURLConnection {
        val c = URL(base() + path).openConnection() as HttpURLConnection
        c.requestMethod = method
        c.connectTimeout = 10_000
        c.readTimeout = 60_000
        c.instanceFollowRedirects = false // never forward the token to another host
        token()?.let { c.setRequestProperty("Authorization", "Bearer $it") }
        return c
    }

    private fun read(c: HttpURLConnection): Any? {
        try {
            val code = c.responseCode
            val text = bounded(if (code < 400) c.inputStream else c.errorStream)
            if (code !in 200..299) {
                val msg = try { JSONObject(text).getString("error") } catch (_: Exception) { "Server error $code" }
                throw ApiError(code, msg)
            }
            return if (text.isBlank()) null else JSONTokener(text).nextValue()
        } finally { c.disconnect() }
    }

    private fun bounded(s: java.io.InputStream?): String {
        if (s == null) return ""
        val out = java.io.ByteArrayOutputStream(); val b = ByteArray(16384)
        s.use { while (true) { val n = it.read(b); if (n < 0) break; out.write(b, 0, n); if (out.size() > MAX_RESPONSE) throw IOException("Response too large") } }
        return out.toString(Charsets.UTF_8.name())
    }

    fun get(path: String) = read(open("GET", path))
    fun delete(path: String) = read(open("DELETE", path))
    fun obj(path: String) = get(path) as? JSONObject ?: throw IOException("Unexpected response")
    fun arr(path: String) = get(path) as? JSONArray ?: throw IOException("Unexpected response")

    fun post(path: String, body: JSONObject) = send("POST", path, body)
    fun put(path: String, body: JSONObject) = send("PUT", path, body)
    fun delete(path: String, body: JSONObject) = send("DELETE", path, body)

    private fun send(method: String, path: String, body: JSONObject): JSONObject? {
        val c = open(method, path)
        c.doOutput = true
        c.setRequestProperty("Content-Type", "application/json")
        c.outputStream.use { it.write(body.toString().toByteArray()) }
        return read(c) as? JSONObject
    }

    /** [region] is sent only when the account has none yet; after that the server uses the account's own. */
    fun identify(photos: List<File>, region: String?): JSONObject {
        val b = "autodex-" + java.util.UUID.randomUUID()
        val c = open("POST", "/v1/identify")
        c.doOutput = true
        c.setChunkedStreamingMode(0)
        c.setRequestProperty("Content-Type", "multipart/form-data; boundary=$b")
        c.outputStream.use { o ->
            if (region != null) o.write("--$b\r\nContent-Disposition: form-data; name=\"region\"\r\n\r\n$region\r\n".toByteArray())
            for (p in photos) {
                o.write("--$b\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"photo.jpg\"\r\nContent-Type: image/jpeg\r\n\r\n".toByteArray())
                p.inputStream().use { it.copyTo(o) }
                o.write("\r\n".toByteArray())
            }
            o.write("--$b--\r\n".toByteArray())
        }
        return read(c) as? JSONObject ?: throw IOException("Unexpected response")
    }
}

fun JSONArray.objects(): List<JSONObject> = (0 until length()).map { getJSONObject(it) }
fun JSONObject.str(k: String): String? = if (isNull(k)) null else optString(k)
