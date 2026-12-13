package app.autodex

import org.json.JSONObject
import java.io.File

/**
 * JNI entry points of libautodex.so (native/, Rust, shares its recognition code with the server).
 * Signatures must match native/src/jni.rs; [ABI] guards against a library built from other sources.
 * Current APKs carry no library (no NDK on the build machine yet), so [available] is false and nothing changes.
 */
object Native {
    const val ABI = 1
    val available: Boolean by lazy {
        try { System.loadLibrary("autodex"); abi() == ABI } catch (_: UnsatisfiedLinkError) { false }
    }
    @JvmStatic external fun abi(): Int
    @JvmStatic external fun open(dir: String, threads: Int): Long
    @JvmStatic external fun identify(handle: Long, photos: Array<ByteArray>): String
    @JvmStatic external fun close(handle: Long)
}

/**
 * One loaded model. Calls are serialised and close() releases the handle once: the contract native/src/jni.rs relies on.
 * Its answers are previews. Only the server's own identification can be claimed for XP, so an offline result is kept as
 * a pending shot and sent to /v1/identify when the phone is back online (docs/offline-jni.md).
 */
class OfflineRecognizer private constructor(private var handle: Long) : AutoCloseable {
    companion object {
        fun open(modelDir: File, threads: Int = 2): OfflineRecognizer? {
            if (!Native.available || !File(modelDir, "model.onnx").exists()) return null
            return try { OfflineRecognizer(Native.open(modelDir.path, threads)) } catch (_: IllegalStateException) { null }
        }
    }

    /** Same fields as the server's answer (known, predictions, plates), without a sighting id. */
    @Synchronized fun identify(photos: List<File>): JSONObject {
        check(handle != 0L) { "closed" }
        return JSONObject(Native.identify(handle, photos.map { it.readBytes() }.toTypedArray()))
    }

    @Synchronized override fun close() { val h = handle; handle = 0; if (h != 0L) Native.close(h) }
}
