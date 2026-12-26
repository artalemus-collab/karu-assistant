package net.karu.phone;

import android.Manifest;
import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.ComponentName;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.media.session.MediaController;
import android.media.session.MediaSessionManager;
import android.media.session.PlaybackState;
import android.net.Uri;
import android.provider.AlarmClock;
import android.provider.CalendarContract;
import android.provider.ContactsContract;

import org.json.JSONObject;

import java.util.List;

/** What Karu's replies ask the phone to do (taskd/phone.py): alarms, timers, apps, the phone's music, its calendar. */
final class Actions {
    private Actions() {}

    /** Returns what to show if it couldn't be done, or null. "tab", "sms" and "call" are TalkActivity's (or Remote's).
     *  a is the screen, or the alert service for what was asked at home (then the activities get a task of their own). */
    static String run(Context a, JSONObject act) {
        try {
            switch (act.optString("type")) {
                case "alarm":
                    start(a, new Intent(AlarmClock.ACTION_SET_ALARM)
                            .putExtra(AlarmClock.EXTRA_HOUR, act.optInt("hour"))
                            .putExtra(AlarmClock.EXTRA_MINUTES, act.optInt("minute"))
                            .putExtra(AlarmClock.EXTRA_MESSAGE, act.optString("label", "Karu"))
                            .putExtra(AlarmClock.EXTRA_SKIP_UI, true));
                    return null;
                case "timer":
                    start(a, new Intent(AlarmClock.ACTION_SET_TIMER)
                            .putExtra(AlarmClock.EXTRA_LENGTH, act.optInt("seconds"))
                            .putExtra(AlarmClock.EXTRA_MESSAGE, act.optString("label", "Karu timer"))
                            .putExtra(AlarmClock.EXTRA_SKIP_UI, true));
                    return null;
                case "show_alarms":
                    start(a, new Intent(AlarmClock.ACTION_SHOW_ALARMS));
                    return null;
                case "open":
                    Intent i = a.getPackageManager().getLaunchIntentForPackage(act.optString("pkg"));
                    if (i == null) return act.optString("label") + " isn't on this phone any more.";
                    start(a, i);
                    return null;
                case "media":
                    return media(a, act.optString("cmd"));
                case "url":   // a YouTube video asked for on the phone: the YouTube app takes watch links
                    start(a, new Intent(Intent.ACTION_VIEW, Uri.parse(act.optString("url"))));
                    return null;
                case "share_text":   // "share the lease for 2 days": the link Karu made (share.py), to send on
                    start(a, Intent.createChooser(new Intent(Intent.ACTION_SEND).setType("text/plain")
                            .putExtra(Intent.EXTRA_TEXT, act.optString("text")).putExtra(Intent.EXTRA_SUBJECT, act.optString("title")),
                            act.optString("title", "Share")));
                    return null;
                case "calendar_add":
                    return calendarAdd(a, act);
                case "control_answer":
                    ControlService.answer(act.optBoolean("yes"));
                    return null;
                case "control_stop":
                    ControlService.cancel();
                    return null;
                case "wake":
                    WakeService.turn(a, act.optBoolean("on", true));
                    return null;
                case "announce":
                    Karu.prefs(a).edit().putBoolean("announce", act.optBoolean("on", true)).apply();
                    return null;
                default:
                    return null;
            }
        } catch (ActivityNotFoundException e) {
            return "No app on this phone can do that.";
        } catch (SecurityException e) {
            return "Karu isn't allowed to do that yet (Settings).";
        }
    }

    private static void start(Context c, Intent i) {
        if (!(c instanceof Activity)) i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        c.startActivity(i);
    }

    /** WhatsApp's own call screen for this contact (WhatsApp lists its call actions in the phone's contacts), or null
     *  when the contact has none: not on WhatsApp, or WhatsApp hasn't synced its contacts. */
    static Intent whatsappCall(Context c, JSONObject a) {
        String mime = "vnd.android.cursor.item/vnd.com.whatsapp." + (a.optBoolean("video") ? "video" : "voip") + ".call";
        try (Cursor q = c.getContentResolver().query(ContactsContract.Data.CONTENT_URI, new String[]{ContactsContract.Data._ID},
                ContactsContract.Data.CONTACT_ID + "=? AND " + ContactsContract.Data.MIMETYPE + "=?",
                new String[]{a.optString("contact"), mime}, null)) {
            if (q == null || !q.moveToFirst()) return null;
            return new Intent(Intent.ACTION_VIEW).setDataAndType(Uri.withAppendedPath(ContactsContract.Data.CONTENT_URI, q.getString(0)), mime)
                    .setPackage("com.whatsapp");
        } catch (SecurityException e) {
            return null;
        }
    }

    // ---------------- the phone's own music (Spotify, YouTube Music, ...) ----------------

    /** The player to talk to: the one playing, else the most recent; null without notification access. */
    static MediaController player(Context c) {
        try {
            MediaSessionManager m = c.getSystemService(MediaSessionManager.class);
            List<MediaController> all = m.getActiveSessions(new ComponentName(c, NotifListener.class));
            for (MediaController mc : all) {
                PlaybackState s = mc.getPlaybackState();
                if (s != null && s.getState() == PlaybackState.STATE_PLAYING) return mc;
            }
            return all.isEmpty() ? null : all.get(0);
        } catch (SecurityException e) {
            return null;
        }
    }

    /** "playing:Spotify", "paused:Spotify" or "" -- sent with every talk turn so "pause" goes to the right place. */
    static String mediaState(Context c) {
        MediaController mc = player(c);
        boolean other = mc != null && !mc.getPackageName().equals(c.getPackageName());
        if (PlayerService.active() && (PlayerService.playing || PlayerService.preparing || !isPlaying(mc) || !other))
            return (PlayerService.playing || PlayerService.preparing ? "playing:" : "paused:") + "Karu";
        if (mc == null) return "";
        String app = mc.getPackageName();
        try {
            PackageManager pm = c.getPackageManager();
            app = pm.getApplicationLabel(pm.getApplicationInfo(app, 0)).toString();
        } catch (PackageManager.NameNotFoundException ignored) {}
        return (isPlaying(mc) ? "playing:" : "paused:") + app.replaceAll("[^\\p{L}\\p{N} ._-]", "");
    }

    private static boolean isPlaying(MediaController mc) {
        PlaybackState s = mc == null ? null : mc.getPlaybackState();
        return s != null && s.getState() == PlaybackState.STATE_PLAYING;
    }

    private static String media(Context c, String cmd) {
        if (cmd.equals("louder") || cmd.equals("quieter")) {   // the phone's media volume, whoever is playing
            android.media.AudioManager am = c.getSystemService(android.media.AudioManager.class);
            for (int i = 0; i < 2; i++) am.adjustStreamVolume(android.media.AudioManager.STREAM_MUSIC,
                    cmd.equals("louder") ? android.media.AudioManager.ADJUST_RAISE : android.media.AudioManager.ADJUST_LOWER,
                    i == 0 ? android.media.AudioManager.FLAG_SHOW_UI : 0);
            return null;
        }
        MediaController mc = player(c);
        // Karu's own player directly, not through the media sessions
        if (PlayerService.active() && (PlayerService.playing || PlayerService.preparing || !isPlaying(mc))) {
            boolean on = PlayerService.playing || PlayerService.preparing;
            switch (cmd) {
                case "pause": if (on) PlayerService.toggle(c); break;
                case "play": if (!on) PlayerService.toggle(c); break;
                case "next": PlayerService.next(c); break;
                case "previous": PlayerService.prev(c); break;
            }
            return null;
        }
        if (mc == null) {   // Android didn't say who plays (no notification access, or in a call): the media key reaches the app that last played
            int key = cmd.equals("pause") ? android.view.KeyEvent.KEYCODE_MEDIA_PAUSE : cmd.equals("play") ? android.view.KeyEvent.KEYCODE_MEDIA_PLAY
                    : cmd.equals("next") ? android.view.KeyEvent.KEYCODE_MEDIA_NEXT : android.view.KeyEvent.KEYCODE_MEDIA_PREVIOUS;
            android.media.AudioManager am = c.getSystemService(android.media.AudioManager.class);
            am.dispatchMediaKeyEvent(new android.view.KeyEvent(android.view.KeyEvent.ACTION_DOWN, key));
            am.dispatchMediaKeyEvent(new android.view.KeyEvent(android.view.KeyEvent.ACTION_UP, key));
            return null;
        }
        MediaController.TransportControls t = mc.getTransportControls();
        switch (cmd) {
            case "pause": t.pause(); break;
            case "play": t.play(); break;
            case "next": t.skipToNext(); break;
            case "previous": t.skipToPrevious(); break;
        }
        return null;
    }

    // ---------------- the phone's calendar ----------------

    private static String calendarAdd(Context c, JSONObject act) {
        if (c.checkSelfPermission(Manifest.permission.WRITE_CALENDAR) != PackageManager.PERMISSION_GRANTED)
            return "Karu may not write to your calendar yet (Settings → Allow).";
        long cal = writableCalendar(c);
        if (cal < 0) return "There's no calendar on this phone Karu can write to.";
        boolean allDay = act.optBoolean("all_day");
        long start = act.optLong("start"), end = act.optLong("end");
        ContentValues v = new ContentValues();
        v.put(CalendarContract.Events.CALENDAR_ID, cal);
        v.put(CalendarContract.Events.TITLE, act.optString("title"));
        v.put(CalendarContract.Events.DTSTART, start);
        v.put(CalendarContract.Events.ALL_DAY, allDay ? 1 : 0);
        v.put(CalendarContract.Events.EVENT_TIMEZONE, allDay ? "UTC" : java.time.ZoneId.systemDefault().getId());
        String rrule = act.optString("rrule");
        if (rrule.isEmpty()) {
            v.put(CalendarContract.Events.DTEND, end);
        } else {   // a repeating event takes a duration, not an end
            v.put(CalendarContract.Events.RRULE, rrule);
            v.put(CalendarContract.Events.DURATION, allDay ? "P1D" : "PT" + Math.max(1, (end - start) / 60000) + "M");
        }
        c.getContentResolver().insert(CalendarContract.Events.CONTENT_URI, v);
        SyncJob.now(c);   // so Karu sees it as the phone's too (merged, not twice)
        return null;
    }

    /** The primary calendar of the phone's Google account, else any visible one Karu may write to. */
    private static long writableCalendar(Context c) {
        try (Cursor q = c.getContentResolver().query(CalendarContract.Calendars.CONTENT_URI,
                new String[]{CalendarContract.Calendars._ID, CalendarContract.Calendars.IS_PRIMARY},
                CalendarContract.Calendars.VISIBLE + "=1 AND " + CalendarContract.Calendars.CALENDAR_ACCESS_LEVEL + ">=?",
                new String[]{String.valueOf(CalendarContract.Calendars.CAL_ACCESS_CONTRIBUTOR)}, null)) {
            long any = -1;
            while (q != null && q.moveToNext()) {
                if (q.getInt(1) == 1) return q.getLong(0);
                if (any < 0) any = q.getLong(0);
            }
            return any;
        }
    }
}
