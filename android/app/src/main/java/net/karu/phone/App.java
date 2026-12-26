package net.karu.phone;

import android.app.Application;
import android.content.Context;
import android.os.Build;

import java.io.PrintWriter;
import java.io.StringWriter;
import java.nio.charset.StandardCharsets;

/** Sends a crash's stack trace to the server (/phone/crash, no token needed) before Android closes the app. */
public class App extends Application {
    @Override
    public void onCreate() {
        super.onCreate();
        Thread.UncaughtExceptionHandler android = Thread.getDefaultUncaughtExceptionHandler();
        Thread.setDefaultUncaughtExceptionHandler((t, e) -> {
            Thread send = sender(this, t, e);
            try { send.join(6000); } catch (InterruptedException ignored) {}
            if (android != null) android.uncaughtException(t, e);
        });
        new Thread(this::whyDied, "karu-exits").start();
    }

    /**
     * How this app's earlier runs ended, as Android recorded it: a native crash or exit() leaves the handler above
     * none the wiser. Sent to the crash log once each. If "Hey Karu" is on and the app keeps dying like that since the
     * last update, it switches itself off: the engine mustn't keep taking Karu down.
     */
    private void whyDied() {
        try {
            android.content.SharedPreferences p = Karu.prefs(this);
            long seen = p.getLong("exits_seen2", 0), newest = seen;
            long installed = getPackageManager().getPackageInfo(getPackageName(), 0).lastUpdateTime;
            int deaths = p.getInt("wake_deaths", 0), fresh = 0;
            boolean vadOff = false, localOff = false;
            StringBuilder out = new StringBuilder();
            for (android.app.ApplicationExitInfo x : getSystemService(android.app.ActivityManager.class).getHistoricalProcessExitReasons(getPackageName(), 0, 8)) {
                if (x.getTimestamp() <= seen) continue;
                newest = Math.max(newest, x.getTimestamp());
                int why = x.getReason();
                out.append(new java.text.SimpleDateFormat("HH:mm:ss", java.util.Locale.UK).format(new java.util.Date(x.getTimestamp())))
                        .append(" ").append(exitName(why)).append(" status=").append(x.getStatus())
                        .append(" importance=").append(x.getImportance()).append(" rss=").append(x.getRss() / 1024).append("MB")
                        .append(" process=").append(x.getProcessName()).append(" ").append(x.getDescription()).append('\n');
                if (why == android.app.ApplicationExitInfo.REASON_CRASH_NATIVE) out.append(nativeTrace(x));
                boolean engine = why == android.app.ApplicationExitInfo.REASON_CRASH_NATIVE || why == android.app.ApplicationExitInfo.REASON_EXIT_SELF
                        || why == android.app.ApplicationExitInfo.REASON_SIGNALED;
                if (engine && x.getTimestamp() > installed && p.getBoolean("wake", false)) { deaths++; fresh++; }
                // it died inside the voice detector's first use: back to loudness, for good until it's looked at
                if (why == android.app.ApplicationExitInfo.REASON_CRASH_NATIVE && x.getTimestamp() > installed
                        && java.util.Arrays.asList("open", "run").contains(p.getString("vad_stage", ""))) {
                    vadOff = true;
                }
                if (why == android.app.ApplicationExitInfo.REASON_CRASH_NATIVE && x.getTimestamp() > installed && "run".equals(p.getString("local_stage", ""))) {
                    localOff = true;
                }
            }
            android.content.SharedPreferences.Editor e = p.edit().putLong("exits_seen2", newest).putInt("wake_deaths", deaths);
            if (fresh > 0 && deaths >= 2 && p.getBoolean("wake", false)) {
                e.putBoolean("wake", false);
                out.append("Hey Karu switched itself off after ").append(deaths).append(" deaths\n");
                WakeService.stoppedItself();
            }
            if (localOff) {
                e.putBoolean("local_off", true);
                out.append("Whisper on the phone crashed, so Karu went back to the server's\n");
            }
            if (vadOff) {
                e.putBoolean("vad_off", true);
                out.append("The voice detector crashed, so Karu went back to loudness\n");
            }
            e.apply();
            if (out.length() > 0) note("Karu " + BuildConfig.VERSION_NAME + " on Android " + Build.VERSION.RELEASE + ": how earlier runs ended\n" + out);
        } catch (Exception ex) {
            report(this, ex);
        }
    }

    private static String exitName(int r) {
        switch (r) {
            case android.app.ApplicationExitInfo.REASON_ANR: return "ANR";
            case android.app.ApplicationExitInfo.REASON_CRASH: return "CRASH";
            case android.app.ApplicationExitInfo.REASON_CRASH_NATIVE: return "CRASH_NATIVE";
            case android.app.ApplicationExitInfo.REASON_DEPENDENCY_DIED: return "DEPENDENCY_DIED";
            case android.app.ApplicationExitInfo.REASON_EXCESSIVE_RESOURCE_USAGE: return "EXCESSIVE_RESOURCE_USAGE";
            case android.app.ApplicationExitInfo.REASON_EXIT_SELF: return "EXIT_SELF";
            case android.app.ApplicationExitInfo.REASON_FREEZER: return "FREEZER";
            case android.app.ApplicationExitInfo.REASON_INITIALIZATION_FAILURE: return "INITIALIZATION_FAILURE";
            case android.app.ApplicationExitInfo.REASON_LOW_MEMORY: return "LOW_MEMORY";
            case android.app.ApplicationExitInfo.REASON_OTHER: return "OTHER";
            case android.app.ApplicationExitInfo.REASON_PACKAGE_STATE_CHANGE: return "PACKAGE_STATE_CHANGE";
            case android.app.ApplicationExitInfo.REASON_PACKAGE_UPDATED: return "PACKAGE_UPDATED";
            case android.app.ApplicationExitInfo.REASON_PERMISSION_CHANGE: return "PERMISSION_CHANGE";
            case android.app.ApplicationExitInfo.REASON_SIGNALED: return "SIGNALED";
            case android.app.ApplicationExitInfo.REASON_USER_REQUESTED: return "USER_REQUESTED";
            case android.app.ApplicationExitInfo.REASON_USER_STOPPED: return "USER_STOPPED";
            default: return "reason " + r;
        }
    }

    /**
     * From Android's crash record (a tombstone.proto): why it aborted, the crashing thread's name and frames, and the
     * warnings logged just before. Not the memory and register dumps next to them: tokens could be in there.
     */
    private static String nativeTrace(android.app.ApplicationExitInfo x) {
        StringBuilder b = new StringBuilder();
        try (java.io.InputStream in = x.getTraceInputStream()) {
            if (in == null) return "  (no crash record)\n";
            java.io.ByteArrayOutputStream all = new java.io.ByteArrayOutputStream();
            byte[] buf = new byte[65536];
            for (int r; all.size() < 8 * 1024 * 1024 && (r = in.read(buf)) > 0; ) all.write(buf, 0, r);
            byte[] d = all.toByteArray();
            long[] tid = {-1};
            java.util.List<int[]> threads = new java.util.ArrayList<>(), logs = new java.util.ArrayList<>();
            walk(d, 0, d.length, (f, v, off, len) -> {
                if (f == 6 && len < 0) tid[0] = v;
                else if (f == 14) b.append("  abort message: ").append(str(d, off, Math.min(len, 1500))).append('\n');
                else if (f == 15) walk(d, off, off + len, (f2, v2, o2, l2) -> { if (f2 == 1) b.append("  cause: ").append(str(d, o2, Math.min(l2, 300))).append('\n'); });
                else if (f == 16) threads.add(new int[]{off, len});
                else if (f == 18) logs.add(new int[]{off, len});
            });
            for (int[] t : threads) {
                long[] id = {-1};
                int[] value = {0, 0};
                walk(d, t[0], t[0] + t[1], (f, v, off, len) -> {
                    if (f == 1 && len < 0) id[0] = v;
                    else if (f == 2) { value[0] = off; value[1] = len; }
                });
                if (id[0] != tid[0]) continue;
                int[] n = {0};
                walk(d, value[0], value[0] + value[1], (f, v, off, len) -> {
                    if (f == 2) b.append("  thread: ").append(str(d, off, Math.min(len, 80))).append('\n');
                    else if (f == 7) b.append("  note: ").append(str(d, off, Math.min(len, 200))).append('\n');
                    else if (f == 4 && n[0]++ < 40) {
                        long[] pc = {0}, fo = {0};
                        String[] name = {""}, file = {""};
                        walk(d, off, off + len, (f3, v3, o3, l3) -> {
                            if (f3 == 1) pc[0] = v3;
                            else if (f3 == 5) fo[0] = v3;
                            else if (f3 == 4) name[0] = str(d, o3, Math.min(l3, 200));
                            else if (f3 == 6) file[0] = str(d, o3, Math.min(l3, 200));
                        });
                        b.append("  #").append(n[0] - 1).append(" pc ").append(Long.toHexString(pc[0])).append(" ")
                                .append(file[0].substring(file[0].lastIndexOf('/') + 1));
                        if (!name[0].isEmpty()) b.append(" ").append(name[0]).append("+").append(fo[0]);
                        b.append('\n');
                    }
                });
            }
            java.util.List<String> said = new java.util.ArrayList<>();
            for (int[] l : logs) walk(d, l[0], l[0] + l[1], (f, v, off, len) -> {
                if (f != 2) return;
                long[] pri = {0};
                String[] tag = {""}, msg = {""};
                walk(d, off, off + len, (f2, v2, o2, l2) -> {
                    if (f2 == 4) pri[0] = v2;
                    else if (f2 == 5) tag[0] = str(d, o2, Math.min(l2, 40));
                    else if (f2 == 6) msg[0] = str(d, o2, Math.min(l2, 300));
                });
                if (pri[0] >= 5 || tag[0].toLowerCase(java.util.Locale.ROOT).contains("sherpa")) said.add("  log " + tag[0] + ": " + msg[0] + "\n");
            });
            for (String l : said.subList(Math.max(0, said.size() - 25), said.size())) b.append(l);
        } catch (Exception e) {
            b.append("  (couldn't read the crash record: ").append(e).append(")\n");
        }
        return b.toString();
    }

    private interface Field { void at(int field, long number, int off, int len); }

    /** One level of a protobuf message: numbers come with len -1, strings and sub-messages with off and len. */
    private static void walk(byte[] d, int from, int to, Field out) {
        int[] i = {from};
        while (i[0] < to) {
            long key = varint(d, i);
            int field = (int) (key >>> 3), wire = (int) (key & 7);
            if (wire == 0) {
                out.at(field, varint(d, i), 0, -1);
            } else if (wire == 2) {
                int len = (int) varint(d, i);
                if (len < 0 || i[0] + len > to) return;
                out.at(field, 0, i[0], len);
                i[0] += len;
            } else if (wire == 1) {
                i[0] += 8;
            } else if (wire == 5) {
                i[0] += 4;
            } else {
                return;
            }
        }
    }

    private static long varint(byte[] d, int[] i) {
        long v = 0;
        for (int shift = 0; shift < 64 && i[0] < d.length; shift += 7) {
            byte c = d[i[0]++];
            v |= (long) (c & 0x7f) << shift;
            if (c >= 0) break;
        }
        return v;
    }

    private static String str(byte[] d, int off, int len) { return new String(d, off, len, StandardCharsets.UTF_8); }

    private void note(String text) {
        byte[] b = text.getBytes(StandardCharsets.UTF_8);
        for (int i = 0; i < 4; i++) {   // Tailscale may not be up yet, just after a restart
            try {
                Karu.request(this, "POST", "/phone/crash", "text/plain", b, 8000);
                return;
            } catch (Exception e) {
                try { Thread.sleep(15000); } catch (InterruptedException x) { return; }
            }
        }
    }

    /** An error that was caught, but should still reach the log. */
    static void report(Context c, Throwable e) { sender(c, Thread.currentThread(), e); }

    private static Thread sender(Context c, Thread t, Throwable e) {
        StringWriter w = new StringWriter();
        w.append("Karu ").append(BuildConfig.VERSION_NAME).append(" on Android ").append(Build.VERSION.RELEASE)
                .append(" (").append(Build.MODEL).append("), thread ").append(t.getName()).append('\n');
        e.printStackTrace(new PrintWriter(w));
        byte[] trace = w.toString().getBytes(StandardCharsets.UTF_8);
        Thread send = new Thread(() -> {   // not on the crashing thread: it may be the main one
            try { Karu.request(c, "POST", "/phone/crash", "text/plain", trace, 5000); } catch (Exception ignored) {}
        });
        send.start();
        return send;
    }
}
