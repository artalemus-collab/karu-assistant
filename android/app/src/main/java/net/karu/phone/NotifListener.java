package net.karu.phone;

import android.app.Notification;
import android.content.pm.PackageManager;
import android.os.Bundle;
import android.service.notification.NotificationListenerService;
import android.service.notification.StatusBarNotification;

import org.json.JSONException;
import org.json.JSONObject;

import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * Every new notification goes to Karu ("what did I miss?"). Ongoing ones (music, navigation, downloads) and group
 * summaries are left out, and so is a repeat of the same notification with the same text.
 */
public class NotifListener extends NotificationListenerService {
    private final ExecutorService send = Executors.newSingleThreadExecutor(), speak = Executors.newSingleThreadExecutor();
    private static volatile Speaker voice;
    private final Map<String, String> seen = new LinkedHashMap<String, String>() {
        @Override protected boolean removeEldestEntry(Map.Entry<String, String> e) { return size() > 300; }
    };

    @Override
    public void onNotificationPosted(StatusBarNotification sbn) {
        Notification n = sbn.getNotification();
        if (sbn.getPackageName().equals(getPackageName()) || sbn.isOngoing()
                || (n.flags & Notification.FLAG_GROUP_SUMMARY) != 0) return;
        Bundle x = n.extras;
        String title = str(x.getCharSequence(Notification.EXTRA_TITLE));
        String text = str(x.getCharSequence(Notification.EXTRA_BIG_TEXT));
        if (text.isEmpty()) text = str(x.getCharSequence(Notification.EXTRA_TEXT));
        if (title.isEmpty() && text.isEmpty()) return;
        String sig = title + "\n" + text;
        String say = Announcer.line(this, sbn);   // keeps its own list: "ok" twice is two messages
        if (say != null) speak.execute(() -> {
            if (voice == null) voice = new Speaker(this);
            voice.say(say);
        });
        if (sig.equals(seen.put(sbn.getKey(), sig))) return;
        try {
            Sync.queue(this, new JSONObject().put("key", sbn.getKey()).put("pkg", sbn.getPackageName())
                    .put("app", label(sbn.getPackageName())).put("title", Sync.trim(title, 200))
                    .put("text", Sync.trim(text, 1000)).put("ts", sbn.getPostTime()));
        } catch (JSONException e) {
            return;
        }
        if (Karu.prefs(this).getBoolean("sync", true)) send.execute(() -> Sync.flushOutbox(this));
    }

    /** The microphone is about to listen: not over a message being read out. */
    static void hush() {
        Speaker v = voice;
        if (v != null) v.stop();
    }

    private String label(String pkg) {
        PackageManager pm = getPackageManager();
        try {
            return pm.getApplicationLabel(pm.getApplicationInfo(pkg, 0)).toString();
        } catch (PackageManager.NameNotFoundException e) {
            return pkg;
        }
    }

    private static String str(CharSequence s) { return s == null ? "" : s.toString().trim(); }

    @Override
    public void onDestroy() {
        send.shutdown();
        speak.shutdown();
        hush();
        super.onDestroy();
    }
}
