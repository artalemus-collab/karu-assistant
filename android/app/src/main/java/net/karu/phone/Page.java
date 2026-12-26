package net.karu.phone;

import android.view.View;

import org.json.JSONObject;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** One of the hub's screens (TalkActivity's bottom bar). Built the first time it's opened. */
abstract class Page {
    static final ExecutorService POOL = Executors.newCachedThreadPool();
    final TalkActivity a;
    private View root;

    Page(TalkActivity a) { this.a = a; }

    final View view() {
        if (root == null) root = build();
        return root;
    }

    abstract View build();

    /** Opened (again): refresh. */
    void shown() {}

    void hidden() {}

    /** Back pressed on this screen: true if it went back within itself (Files: up a folder). */
    boolean back() { return false; }

    /** From a voice command, e.g. {"q": "beach"} for Photos. */
    void open(JSONObject args) {}

    interface Job<T> { T run() throws Exception; }

    interface Done<T> { void with(T result); }

    /** Runs job off the main thread; ok or fail back on it, unless the screen is gone. */
    <T> void bg(Job<T> job, Done<T> ok, Done<String> fail) {
        POOL.execute(() -> {
            try {
                T r = job.run();
                a.ui(() -> ok.with(r));
            } catch (Exception e) {
                String m = e.getMessage() != null ? e.getMessage() : "Can't reach Karu";
                if (fail != null) a.ui(() -> fail.with(m));
            }
        });
    }
}
