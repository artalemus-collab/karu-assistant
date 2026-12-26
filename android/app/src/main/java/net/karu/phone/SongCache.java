package net.karu.phone;

import android.content.Context;
import android.net.ConnectivityManager;
import android.net.NetworkCapabilities;
import android.os.SystemClock;

import java.io.File;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * Songs saved on the phone ahead of time, so the music plays on through a weak signal: while one plays, the player asks
 * for it and the next few to be downloaded (one at a time, in order), and plays each from here once it's saved. On mobile
 * data they come at 128 kbps at most (the server's br=), on Wi-Fi as they are. Kept in the app's cache, up to LIMIT,
 * the least recently played going first; Android may also clear it when the phone is short of space.
 */
final class SongCache {
    static final int AHEAD = 3;                       // songs after the one playing
    private static final long LIMIT = 500L << 20;
    private static final int TRIES = 4;

    interface Listener {
        /** On the download thread: `id` is saved (ok), or couldn't be after TRIES tries (the signal's gone). */
        void done(String id, boolean ok);
    }

    private static final ExecutorService ONE = Executors.newSingleThreadExecutor();
    private static final List<String> wanted = new ArrayList<>();
    private static boolean running;
    private static volatile Listener listener;

    private SongCache() {}

    private static File dir(Context c) {
        File d = new File(c.getCacheDir(), "music");
        if (!d.isDirectory() && !d.mkdirs()) d = c.getCacheDir();
        return d;
    }

    private static File file(Context c, String id) { return new File(dir(c), id + ".mp3"); }

    /** The saved song, or null; marks it played just now (it's the last to go). */
    static File ready(Context c, String id) {
        File f = file(c, id);
        if (!f.isFile() || f.length() == 0) return null;
        if (!f.setLastModified(System.currentTimeMillis())) { /* only affects which song goes first */ }
        return f;
    }

    /** Still to be downloaded (or downloading now). */
    static boolean pending(String id) {
        synchronized (wanted) { return wanted.contains(id); }
    }

    /** Mobile data (or no network): smaller files. */
    static boolean metered(Context c) {
        ConnectivityManager cm = c.getSystemService(ConnectivityManager.class);
        NetworkCapabilities n = cm == null ? null : cm.getNetworkCapabilities(cm.getActiveNetwork());
        return n == null || !n.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED);
    }

    /** What to add to a /music/media stream link: the bitrate cap on mobile data. */
    static String quality(Context c) { return metered(c) ? "&br=128" : ""; }

    /** Downloads these songs in this order (the one playing first), replacing what was asked before. */
    static void ahead(Context c, List<String> ids, Listener l) {
        Context a = c.getApplicationContext();
        listener = l;
        synchronized (wanted) {
            wanted.clear();
            for (String id : ids) if (!id.isEmpty() && !wanted.contains(id) && ready(a, id) == null) wanted.add(id);
            if (running || wanted.isEmpty()) return;
            running = true;
        }
        ONE.execute(() -> work(a));
    }

    private static void work(Context c) {
        int fails = 0;
        while (true) {
            String id;
            synchronized (wanted) {
                if (wanted.isEmpty()) { running = false; return; }
                id = wanted.get(0);
            }
            boolean ok = false, give = false;
            try {
                String url = Karu.getJson(c, "/phone/music/stream/" + id + "?json=1").optString("url");
                Karu.download(c, url + quality(c), file(c, id), 30000);
                ok = true;
                fails = 0;
                trim(c);
            } catch (Exception e) {
                give = e instanceof Karu.HttpError && ((Karu.HttpError) e).code == 404 || ++fails >= TRIES;
                if (!give) SystemClock.sleep(fails * 5000L);
            }
            if (ok || give) {
                synchronized (wanted) {
                    wanted.remove(id);
                    if (give && fails >= TRIES) { wanted.clear(); fails = 0; }   // no signal: the next ones wouldn't come either
                }
                Listener l = listener;
                if (l != null) l.done(id, ok);
            }
        }
    }

    /** Over LIMIT: the least recently played go first, never one that's wanted now. Leftover .part files go too. */
    private static void trim(Context c) {
        File[] all = dir(c).listFiles();
        if (all == null) return;
        Arrays.sort(all, (a, b) -> Long.compare(a.lastModified(), b.lastModified()));
        long total = 0;
        for (File f : all) total += f.length();
        long old = System.currentTimeMillis() - 3600_000L;
        for (File f : all) {
            String n = f.getName();
            boolean part = n.endsWith(".part");
            if (part ? f.lastModified() > old : total <= LIMIT) continue;
            if (!part && pending(n.replaceFirst("\\.mp3$", ""))) continue;
            long len = f.length();
            if (f.delete()) total -= len;
        }
    }
}
