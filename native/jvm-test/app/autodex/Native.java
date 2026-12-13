package app.autodex;

/** Same native methods, and so the same JNI symbols, as the Kotlin object in android/src/Offline.kt. Host test only. */
final class Native {
    static native int abi();
    static native long open(String dir, int threads);
    static native String identify(long handle, byte[][] photos);
    static native void close(long handle);
}
