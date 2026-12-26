package net.karu.phone;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.os.IBinder;

import org.json.JSONArray;
import org.json.JSONObject;

/**
 * Karu's own notifications (server alerts, anything sent to /phone/notify), with no Google relay: one long poll
 * to /phone/inbox over Tailscale, always waiting. Android insists on a notification while it runs; it sits in the
 * quietest channel, and a long press on it hides it for good.
 */
public class AlertService extends Service {
    private static final String CH_LINK = "link", CH_ALERT = "alerts", CH_NEWS = "news";
    private static final int ONGOING = 1;
    private volatile boolean running;
    private Thread loop;

    static void start(Context c) {
        if (!Karu.configured(c) || !Karu.prefs(c).getBoolean("alerts", true)) { c.stopService(new Intent(c, AlertService.class)); return; }
        try {
            c.startForegroundService(new Intent(c, AlertService.class));
        } catch (RuntimeException ignored) {   // not allowed from the background right now: next app start or boot
        }
    }

    @Override
    public void onCreate() {
        super.onCreate();
        NotificationManager nm = getSystemService(NotificationManager.class);
        nm.createNotificationChannel(new NotificationChannel(CH_LINK, "Connection to Karu", NotificationManager.IMPORTANCE_MIN));
        nm.createNotificationChannel(new NotificationChannel(CH_ALERT, "Server alerts", NotificationManager.IMPORTANCE_HIGH));
        nm.createNotificationChannel(new NotificationChannel(CH_NEWS, "Karu news", NotificationManager.IMPORTANCE_DEFAULT));
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        startForeground(ONGOING, ongoing("Waiting for Karu's alerts"), ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
        if (loop == null || !loop.isAlive()) {
            running = true;
            loop = new Thread(this::poll, "karu-alerts");
            loop.start();
        }
        return START_STICKY;
    }

    @Override
    public void onDestroy() {
        running = false;
        if (loop != null) loop.interrupt();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent i) { return null; }

    private void poll() {
        long backoff = 5000;
        boolean down = false;
        while (running) {
            try {
                long after = Karu.prefs(this).getLong("inbox_last", -1);
                JSONObject r = Karu.parse(Karu.request(this, "GET", "/phone/inbox?after=" + after + "&wait=50", null, null, 70000));
                JSONArray notes = r.optJSONArray("notes");
                for (int i = 0; notes != null && i < notes.length(); i++) show(notes.getJSONObject(i));
                JSONArray todo = r.optJSONArray("commands");   // asked at home, for this phone
                for (int i = 0; todo != null && i < todo.length(); i++) {
                    JSONObject a = todo.getJSONObject(i);
                    new android.os.Handler(android.os.Looper.getMainLooper()).post(() -> Remote.run(this, a));
                }
                Karu.prefs(this).edit().putLong("inbox_last", r.optLong("last", after)).apply();
                if (down) { down = false; update("Waiting for Karu's alerts"); }
                backoff = 5000;
            } catch (Exception e) {
                if (!running) return;
                if (!down) { down = true; update("Can't reach Karu right now (Tailscale off?)"); }
                try { Thread.sleep(backoff); } catch (InterruptedException x) { return; }
                backoff = Math.min(backoff * 2, 120000);
            }
        }
    }

    private void show(JSONObject n) {
        String level = n.optString("level"), tag = n.optString("tag"), tab = n.optString("tab");
        Intent open = new Intent(this, TalkActivity.class).setAction(TalkActivity.ACTION_TAB).putExtra("tab", tab)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        int id = notificationId(n);
        Notification.Builder b = new Notification.Builder(this, level.equals("bad") || level.equals("warn") ? CH_ALERT : CH_NEWS)
                .setSmallIcon(R.drawable.ic_mic)
                .setContentTitle(n.optString("title"))
                .setContentText(n.optString("body"))
                .setStyle(new Notification.BigTextStyle().bigText(n.optString("body")))
                .setWhen((long) (n.optDouble("ts") * 1000)).setShowWhen(true)
                .setAutoCancel(true)
                .setContentIntent(PendingIntent.getActivity(this, id, open, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT));
        if (level.equals("bad")) b.setColor(0xFFFF5A5F);
        else if (level.equals("ok")) b.setColor(0xFF4CAF50);
        try { getSystemService(NotificationManager.class).notify(id, b.build()); } catch (SecurityException ignored) {}
    }

    /** The Android notification a note is shown as (a tag shares one: the newer replaces the older). */
    static int notificationId(JSONObject n) {
        String tag = n.optString("tag");
        return tag.isEmpty() ? 1000 + (int) n.optLong("id") : 100000 + (tag.hashCode() & 0xffff);
    }

    /** Removed by hand in the app: off the phone's notifications too. n null: all of Karu's alerts. */
    static void cancel(Context c, JSONObject n) {
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        if (n != null) { nm.cancel(notificationId(n)); return; }
        for (android.service.notification.StatusBarNotification s : nm.getActiveNotifications())
            if (s.getId() >= 1000) nm.cancel(s.getId());   // not the "connection to Karu" one, nor the player's
    }

    private Notification ongoing(String text) {
        return new Notification.Builder(this, CH_LINK).setSmallIcon(R.drawable.ic_mic).setContentTitle("Karu")
                .setContentText(text).setOngoing(true)
                .setContentIntent(PendingIntent.getActivity(this, 0, new Intent(this, TalkActivity.class), PendingIntent.FLAG_IMMUTABLE))
                .build();
    }

    private void update(String text) {
        try { getSystemService(NotificationManager.class).notify(ONGOING, ongoing(text)); } catch (SecurityException ignored) {}
    }
}
