package net.karu.phone;

import android.Manifest;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.database.Cursor;
import android.provider.ContactsContract;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.time.LocalTime;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Plain commands done on the phone, at once, with no server: Commands understands the words, this has the phone's apps and
 * contacts and shapes the answer like /phone/talk's. The server hears about them afterwards, whenever it can, so the "Phone"
 * chat is still the whole conversation.
 */
final class LocalCommands {
    private static final long ALARM_FOLLOWS_MS = 120_000, APPS_KEEP_MS = 300_000;
    private static final int OUTBOX_MAX = 50;
    private static long alarmAt, appsAt;
    private static Map<String, String[]> apps;

    private LocalCommands() {}

    /** {heard, reply, action, buttons}, or null: for the server. offline: there's no server to ask. */
    static JSONObject fast(Context c, String words, String media, boolean offline) {
        if (ControlService.busy()) return null;   // "stop", "yes": about what it's doing
        LocalTime now = LocalTime.now();
        Commands.Hit h = Commands.fast(words, media, now.getHour() * 60 + now.getMinute(), System.currentTimeMillis() - alarmAt < ALARM_FOLLOWS_MS, offline, apps(c));
        if (h == null) return null;
        if (h.kind.equals("alarm") || h.kind.equals("ask_alarm")) alarmAt = System.currentTimeMillis();
        try {
            JSONObject a = null;
            switch (h.kind) {
                case "media": a = new JSONObject().put("type", "media").put("cmd", h.cmd).put("app", h.app); break;
                case "alarm": a = new JSONObject().put("type", "alarm").put("hour", h.hour).put("minute", h.minute).put("label", h.label); break;
                case "timer": a = new JSONObject().put("type", "timer").put("seconds", h.seconds).put("label", h.label); break;
                case "show_alarms": a = new JSONObject().put("type", "show_alarms"); break;
                case "open": a = new JSONObject().put("type", "open").put("pkg", h.pkg).put("label", h.label); break;
                default:
            }
            return answer(words, h.say, a);
        } catch (JSONException e) {
            return null;
        }
    }

    /** No server: calls and texts from the phone's own contacts. Null if these words aren't one. */
    static JSONObject offline(Context c, String words) {
        if (c.checkSelfPermission(Manifest.permission.READ_CONTACTS) != PackageManager.PERMISSION_GRANTED) return null;
        List<String> names = new ArrayList<>(), numbers = new ArrayList<>(), ids = new ArrayList<>();
        Map<String, Integer> seen = new LinkedHashMap<>();
        try (Cursor q = c.getContentResolver().query(ContactsContract.CommonDataKinds.Phone.CONTENT_URI,
                new String[]{ContactsContract.CommonDataKinds.Phone.CONTACT_ID, ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME, ContactsContract.CommonDataKinds.Phone.NUMBER}, null, null, null)) {
            while (q != null && q.moveToNext()) {
                String id = q.getString(0), name = q.getString(1), number = q.getString(2);
                if (name == null || number == null || seen.containsKey(id)) continue;
                seen.put(id, names.size());
                names.add(name);
                numbers.add(number);
                ids.add(id);
            }
        } catch (RuntimeException e) {
            return null;
        }
        Commands.Hit h = Commands.offline(words, names);
        if (h == null) return null;
        try {
            JSONObject a;
            switch (h.kind) {
                case "wa_call": a = new JSONObject().put("type", "wa_call").put("name", h.name).put("contact", ids.get(h.index)).put("video", false); break;
                case "sms": a = new JSONObject().put("type", "sms").put("name", h.name).put("number", numbers.get(h.index)).put("body", h.body); break;
                default: a = new JSONObject().put("type", "call").put("name", h.name).put("number", numbers.get(h.index));
            }
            return answer(words, h.say, a);
        } catch (JSONException e) {
            return null;
        }
    }

    private static JSONObject answer(String words, String say, JSONObject action) throws JSONException {
        return new JSONObject().put("heard", words).put("reply", say).put("action", action == null ? JSONObject.NULL : action).put("buttons", new JSONArray()).put("here", true);
    }

    /** The launcher's apps, for "open Spotify", as Sync gives them to the server. */
    private static synchronized Map<String, String[]> apps(Context c) {
        if (apps != null && System.currentTimeMillis() - appsAt < APPS_KEEP_MS) return apps;
        Map<String, String[]> out = new LinkedHashMap<>();
        PackageManager pm = c.getPackageManager();
        for (ResolveInfo r : pm.queryIntentActivities(new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER), 0)) {
            String pkg = r.activityInfo.packageName;
            if (pkg.equals(c.getPackageName())) continue;
            String label = r.loadLabel(pm).toString();
            out.putIfAbsent(Commands.norm(label), new String[]{pkg, label});
        }
        apps = out;
        appsAt = System.currentTimeMillis();
        return out;
    }

    // ---------------- telling the server afterwards ----------------

    /** This turn, for the "Phone" chat: sent now if possible, kept until it is. */
    static void tell(Context c0, String heard, String reply) {
        Context c = c0.getApplicationContext();
        synchronized (LocalCommands.class) {
            try {
                JSONArray all = new JSONArray(Karu.prefs(c).getString("said_outbox", "[]"));
                all.put(new JSONObject().put("text", heard).put("reply", reply).put("at", System.currentTimeMillis() / 1000.0));
                while (all.length() > OUTBOX_MAX) all.remove(0);
                Karu.prefs(c).edit().putString("said_outbox", all.toString()).apply();
            } catch (JSONException ignored) {
            }
        }
        flush(c);
    }

    /** Sends what's waiting, if it can. */
    static void flush(Context c0) {
        Context c = c0.getApplicationContext();
        new Thread(() -> {
            String waiting;
            synchronized (LocalCommands.class) { waiting = Karu.prefs(c).getString("said_outbox", "[]"); }
            if (waiting.equals("[]")) return;
            try {
                int n = new JSONArray(waiting).length();
                Karu.request(c, "POST", "/phone/said", "application/json",
                        new JSONObject().put("items", new JSONArray(waiting)).toString().getBytes(java.nio.charset.StandardCharsets.UTF_8), 15000);
                synchronized (LocalCommands.class) {
                    JSONArray all = new JSONArray(Karu.prefs(c).getString("said_outbox", "[]")), rest = new JSONArray();
                    for (int i = n; i < all.length(); i++) rest.put(all.get(i));
                    Karu.prefs(c).edit().putString("said_outbox", rest.toString()).apply();
                }
            } catch (Exception ignored) {   // no signal: next time
            }
        }, "karu-said").start();
    }
}
