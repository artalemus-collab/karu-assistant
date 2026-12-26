package net.karu.phone;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.telephony.SmsManager;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;

/**
 * What the owner asked Karu at home to do on this phone (taskd/phone.py remote(), delivered with AlertService's long poll).
 * Alarms, timers, the music and apps just happen, with a quiet note saying so; a text waits in a notification for
 * Send (only with the phone unlocked), a call for a tap.
 */
final class Remote {
    private static final String CH = "fromhome";

    private Remote() {}

    static void run(Context c, JSONObject a) {
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        nm.createNotificationChannel(new NotificationChannel(CH, "Asked at home", NotificationManager.IMPORTANCE_HIGH));
        String type = a.optString("type");
        int id = 3000 + (int) (System.currentTimeMillis() % 1000);
        switch (type) {
            case "sms": {
                Intent send = new Intent(c, SmsSend.class).putExtra("number", a.optString("number"))
                        .putExtra("body", a.optString("body")).putExtra("name", a.optString("name")).putExtra("id", id);
                Notification.Action.Builder gb = new Notification.Action.Builder(null, "Send",
                        PendingIntent.getBroadcast(c, id, send, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT));
                if (android.os.Build.VERSION.SDK_INT >= 31) gb.setAuthenticationRequired(true);   // not from the lock screen
                Notification.Action go = gb.build();
                Notification.Action no = new Notification.Action.Builder(null, "Cancel",
                        PendingIntent.getBroadcast(c, id + 1, new Intent(c, SmsSend.class).putExtra("id", id).putExtra("cancel", true),
                                PendingIntent.FLAG_IMMUTABLE)).build();
                post(c, id, builder(c, "Text " + a.optString("name") + "?", a.optString("body")).addAction(go).addAction(no));
                return;
            }
            case "call": {
                Intent call = new Intent(Intent.ACTION_CALL, Uri.fromParts("tel", a.optString("number"), null));
                post(c, id, builder(c, "Call " + a.optString("name"), "Asked at home · tap to call")
                        .setContentIntent(PendingIntent.getActivity(c, id, call, PendingIntent.FLAG_IMMUTABLE)).setAutoCancel(true));
                return;
            }
            case "wa_call": {
                Intent call = Actions.whatsappCall(c, a);
                if (call == null) { post(c, id, builder(c, "Couldn't call " + a.optString("name"), "They aren't on WhatsApp on this phone.")); return; }
                post(c, id, builder(c, "Call " + a.optString("name") + " on WhatsApp", "Asked at home · tap to call")
                        .setContentIntent(PendingIntent.getActivity(c, id, call, PendingIntent.FLAG_IMMUTABLE)).setAutoCancel(true));
                return;
            }
            case "tab": {   // "show me photos of the beach" at home: the phone opens Photos on that search
                Intent open = new Intent(c, TalkActivity.class).setAction(TalkActivity.ACTION_TAB)
                        .putExtra("tab", a.optString("tab")).putExtra("q", a.optString("q")).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                try {
                    c.startActivity(open);
                } catch (RuntimeException e) {
                    post(c, id, builder(c, "Tap to see your photos", a.optString("q"))
                            .setContentIntent(PendingIntent.getActivity(c, id, open, PendingIntent.FLAG_IMMUTABLE)).setAutoCancel(true));
                }
                return;
            }
            case "play": {
                JSONArray ts = a.optJSONArray("tracks");
                List<JSONObject> songs = new ArrayList<>();
                for (int i = 0; ts != null && i < ts.length(); i++) songs.add(ts.optJSONObject(i));
                try {
                    PlayerService.play(c, songs, 0);
                } catch (RuntimeException e) {   // Android didn't let it start from the background: one tap does
                    Intent open = new Intent(c, TalkActivity.class).setAction(TalkActivity.ACTION_TAB).putExtra("tab", "music");
                    post(c, id, builder(c, "Tap to play " + a.optString("label"), "Asked at home")
                            .setContentIntent(PendingIntent.getActivity(c, id, open, PendingIntent.FLAG_IMMUTABLE)).setAutoCancel(true));
                }
                return;
            }
            default: {
                String problem = Actions.run(c, a);
                String what = done(a);
                if (problem != null) post(c, id, builder(c, what, problem));
                else if (!what.isEmpty()) post(c, id, builder(c, what, "Asked at home").setTimeoutAfter(120000).setAutoCancel(true));
            }
        }
    }

    /** "⏰ Alarm set for 07:00" and so on, for the quiet note. */
    private static String done(JSONObject a) {
        switch (a.optString("type")) {
            case "alarm": return String.format(java.util.Locale.UK, "⏰ Alarm set for %02d:%02d", a.optInt("hour"), a.optInt("minute"));
            case "timer": return "⏱ Timer set for " + (a.optInt("seconds") >= 60 ? a.optInt("seconds") / 60 + " min" : a.optInt("seconds") + " s");
            case "calendar_add": return "📅 Added " + a.optString("title");
            case "open": return "Opened " + a.optString("label");
            default: return "";
        }
    }

    private static Notification.Builder builder(Context c, String title, String text) {
        return new Notification.Builder(c, CH).setSmallIcon(R.drawable.ic_mic).setContentTitle(title).setContentText(text)
                .setStyle(new Notification.BigTextStyle().bigText(text)).setColor(Ui.ACCENT);
    }

    private static void post(Context c, int id, Notification.Builder b) {
        try { c.getSystemService(NotificationManager.class).notify(id, b.build()); } catch (SecurityException ignored) {}
    }

    /** The text notification's buttons: Send (the phone unlocked, Android asks first) or Cancel. */
    public static final class SmsSend extends BroadcastReceiver {
        @Override
        public void onReceive(Context c, Intent i) {
            NotificationManager nm = c.getSystemService(NotificationManager.class);
            int id = i.getIntExtra("id", 0);
            nm.cancel(id);
            if (i.getBooleanExtra("cancel", false)) return;
            String to = i.getStringExtra("name");
            try {
                SmsManager sms = c.getSystemService(SmsManager.class);
                ArrayList<String> parts = sms.divideMessage(i.getStringExtra("body"));
                sms.sendMultipartTextMessage(i.getStringExtra("number"), null, parts, null, null);
                post(c, id, builder(c, "Sent to " + to, i.getStringExtra("body")).setTimeoutAfter(60000));
            } catch (RuntimeException e) {
                post(c, id, builder(c, "Couldn't text " + to, "Karu may not send texts yet (Settings → Allow)."));
            }
        }
    }
}
