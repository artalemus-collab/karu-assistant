package net.karu.phone;

import android.app.Notification;
import android.app.NotificationManager;
import android.app.Person;
import android.content.Context;
import android.media.AudioDeviceInfo;
import android.media.AudioManager;
import android.os.Bundle;
import android.os.Parcelable;
import android.service.notification.StatusBarNotification;

import java.time.LocalTime;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * New WhatsApp messages said out loud, in Karu's voice: "Tom said: I'm ready to go." Off with the Settings
 * switch or "stop reading my messages". Quiet when the phone should be: silent or vibrate (unless headphones are
 * on), Do Not Disturb, a call, the microphone in use, or at night. A chat muted in WhatsApp posts nothing, so it
 * stays quiet too.
 */
final class Announcer {
    private static final long FRESH_MS = 120_000;
    private static final Set<String> said = Collections.newSetFromMap(new LinkedHashMap<String, Boolean>() {
        @Override protected boolean removeEldestEntry(Map.Entry<String, Boolean> e) { return size() > 200; }
    });

    private Announcer() {}

    /** What to say for this notification, or null. */
    static String line(Context c, StatusBarNotification sbn) {
        String pkg = sbn.getPackageName();
        if (!pkg.equals("com.whatsapp") && !pkg.equals("com.whatsapp.w4b")) return null;
        if (!Karu.prefs(c).getBoolean("announce", true) || !goodMoment(c)) return null;
        Notification n = sbn.getNotification();
        Bundle x = n.extras;
        Parcelable[] all = x.getParcelableArray(Notification.EXTRA_MESSAGES);
        CharSequence chat = x.getBoolean(Notification.EXTRA_IS_GROUP_CONVERSATION) ? x.getCharSequence(Notification.EXTRA_CONVERSATION_TITLE) : null;
        List<String> out = new ArrayList<>();
        long now = System.currentTimeMillis();
        if (all != null && all.length > 0) {
            for (Parcelable p : all) {
                if (!(p instanceof Bundle)) continue;
                Bundle m = (Bundle) p;
                long at = m.getLong("time", sbn.getPostTime());
                String who = sender(m);
                CharSequence text = m.getCharSequence("text");
                if (who == null || text == null || now - at > FRESH_MS) continue;   // who == null: the owner's own message
                if (said.add(who + "|" + at + "|" + text)) out.add(sentence(who, chat, text.toString()));
            }
        } else if (Notification.CATEGORY_MESSAGE.equals(n.category) && now - sbn.getPostTime() <= FRESH_MS) {
            CharSequence who = x.getCharSequence(Notification.EXTRA_TITLE), text = x.getCharSequence(Notification.EXTRA_TEXT);
            if (who != null && text != null && said.add(who + "|" + text)) out.add(sentence(who.toString(), null, text.toString()));
        }
        if (out.isEmpty()) return null;
        // a burst: the last few, not a long recital
        return String.join(" ", out.subList(Math.max(0, out.size() - 3), out.size()));
    }

    private static String sender(Bundle m) {
        Object p = m.get("sender_person");
        if (p instanceof Person) {
            CharSequence name = ((Person) p).getName();
            return name == null ? null : name.toString();
        }
        CharSequence s = m.getCharSequence("sender");
        return s == null ? null : s.toString();
    }

    static String sentence(String who, CharSequence chat, String text) {
        String name = plain(who).trim();
        String where = chat == null ? "" : " in " + plain(chat.toString()).trim();
        String t = text.replaceAll("\\s+", " ").trim();
        for (String[] k : new String[][]{{"📷", "a photo"}, {"🎥", "a video"}, {"📹", "a video"}, {"🎤", "a voice message"}, {"🎵", "an audio message"},
                {"📄", "a document"}, {"📍", "a location"}, {"👤", "a contact"}, {"📊", "a poll"}, {"👾", "a GIF"}, {"🖼", "a sticker"}}) {
            if (t.startsWith(k[0])) return name + " sent " + k[1] + where + ".";
        }
        String clean = plain(t).trim();
        if (clean.isEmpty()) return name + " sent an emoji" + where + ".";
        if (clean.length() > 300) clean = clean.substring(0, 300) + "…";
        return name + " said" + where + ": " + clean + (clean.matches(".*[.!?…]$") ? "" : ".");
    }

    private static String plain(String s) { return s.replaceAll("[\\p{So}\\p{Sk}\\p{Cs}\\p{Cf}\\p{Cn}\\p{Co}\\uFE0F\\u20E3]", ""); }

    private static boolean goodMoment(Context c) {
        int h = LocalTime.now().getHour();
        if (h >= 23 || h < 7) return false;
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        if (nm.getCurrentInterruptionFilter() > NotificationManager.INTERRUPTION_FILTER_ALL) return false;
        AudioManager am = c.getSystemService(AudioManager.class);
        if (am.getMode() != AudioManager.MODE_NORMAL || !am.getActiveRecordingConfigurations().isEmpty()) return false;
        return am.getRingerMode() == AudioManager.RINGER_MODE_NORMAL || headphones(am);
    }

    static boolean headphones(AudioManager am) {
        for (AudioDeviceInfo d : am.getDevices(AudioManager.GET_DEVICES_OUTPUTS)) {
            switch (d.getType()) {
                case AudioDeviceInfo.TYPE_BLUETOOTH_A2DP: case AudioDeviceInfo.TYPE_BLUETOOTH_SCO: case AudioDeviceInfo.TYPE_BLE_HEADSET:
                case AudioDeviceInfo.TYPE_WIRED_HEADPHONES: case AudioDeviceInfo.TYPE_WIRED_HEADSET: case AudioDeviceInfo.TYPE_USB_HEADSET:
                    return true;
                default:
            }
        }
        return false;
    }
}
