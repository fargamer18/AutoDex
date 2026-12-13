package app.autodex;

import java.nio.file.Files;
import java.nio.file.Path;

/** Runs libautodex through real JNI on the host JVM: every exported function, the error paths, and a real photo. */
public final class NativeTest {
    static int failed = 0;
    static void check(String what, boolean ok) { System.out.println((ok ? "PASS " : "FAIL ") + what); if (!ok) failed++; }
    static boolean throwsIse(Runnable r) { try { r.run(); return false; } catch (IllegalStateException e) { return e.getMessage() != null && !e.getMessage().isEmpty(); } }

    static boolean closeAfter(long h) { boolean ok = h != 0; Native.close(h); return ok; }

    public static void main(String[] a) throws Exception {
        System.load(Path.of(a[0]).toAbsolutePath().toString());
        check("abi is 1", Native.abi() == 1);
        check("missing model directory throws", throwsIse(() -> Native.open("/nonexistent", 1)));
        long h = Native.open(a[1], 1);
        check("open returns a handle", h != 0);
        byte[] photo = Files.readAllBytes(Path.of(a[2]));
        String r = Native.identify(h, new byte[][] { photo });
        System.out.println("answer " + r);
        check("answer has the server's fields", r.contains("\"known\"") && r.contains("\"predictions\"") && r.contains("\"plates\""));
        check("two angles", Native.identify(h, new byte[][] { photo, photo }).contains("\"known\""));
        check("no photos throws", throwsIse(() -> Native.identify(h, new byte[0][])));
        check("five photos throws", throwsIse(() -> Native.identify(h, new byte[][] { photo, photo, photo, photo, photo })));
        check("garbage throws", throwsIse(() -> Native.identify(h, new byte[][] { "not an image".getBytes() })));
        check("null array element throws", throwsIse(() -> Native.identify(h, new byte[][] { null })));
        check("null array throws", throwsIse(() -> Native.identify(h, null)));
        check("over 8 MB throws before copying", throwsIse(() -> Native.identify(h, new byte[][] { new byte[(8 << 20) + 1] })));
        check("closed handle (0) throws", throwsIse(() -> Native.identify(0, new byte[][] { photo })));
        check("usable after errors", Native.identify(h, new byte[][] { photo }).equals(r));
        check("invented handle throws", throwsIse(() -> Native.identify(h + 1000, new byte[][] { photo })));
        check("negative thread count is clamped", closeAfter(Native.open(a[1], -5)));
        // Four threads identify while a fifth closes the engine: each call either answers or throws, nothing crashes.
        java.util.concurrent.atomic.AtomicInteger answered = new java.util.concurrent.atomic.AtomicInteger(), refused = new java.util.concurrent.atomic.AtomicInteger();
        Thread[] ts = new Thread[4];
        for (int i = 0; i < 4; i++) ts[i] = new Thread(() -> { for (int k = 0; k < 6; k++) { try { if (Native.identify(h, new byte[][] { photo }).equals(r)) answered.incrementAndGet(); } catch (IllegalStateException e) { refused.incrementAndGet(); } } });
        for (Thread t : ts) t.start();
        Thread.sleep(150);
        Native.close(h);
        for (Thread t : ts) t.join();
        System.out.println("concurrent: " + answered + " answered, " + refused + " refused after close");
        check("concurrent calls and close: all 24 accounted for", answered.get() + refused.get() == 24 && answered.get() > 0);
        check("use after close throws", throwsIse(() -> Native.identify(h, new byte[][] { photo })));
        Native.close(h);
        Native.close(0);
        Native.close(-1);
        check("double and unknown close are no-ops", true);
        System.out.println(failed == 0 ? "ALL PASS" : failed + " FAILED");
        System.exit(failed == 0 ? 0 : 1);
    }
}
