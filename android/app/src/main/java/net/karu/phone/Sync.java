package net.karu.phone;

import android.Manifest;
import android.content.ContentResolver;
import android.content.Context;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.location.Location;
import android.location.LocationManager;
import android.net.Uri;
import android.os.CancellationSignal;
import android.provider.CalendarContract;
import android.provider.CallLog;
import android.provider.ContactsContract;
import android.provider.Telephony;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

/**
 * What the phone tells Karu (POST /phone/sync, see taskd/phone.py). SyncJob runs this every 15 minutes; each part
 * runs only if its permission was given. Texts and calls are re-sent from a little before the last good sync, so
 * a text read since then is marked read on the server too.
 */
final class Sync {
    private static final long MIN = 60_000, HOUR = 60 * MIN, DAY = 24 * HOUR;
    private static final Object OUTBOX = new Object();

    private Sync() {}

    static synchronized void run(Context c, boolean everything) {
        if (!Karu.configured(c) || !Karu.prefs(c).getBoolean("sync", true)) return;
        SharedPreferences p = Karu.prefs(c);
        long now = System.currentTimeMillis();
        flushOutbox(c);
        part(c, "location", () -> location(c), Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION);
        part(c, "sms", () -> sms(c, since(p, "sms", now)), Manifest.permission.READ_SMS);
        part(c, "call", () -> calls(c, since(p, "call", now)), Manifest.permission.READ_CALL_LOG);
        if (everything || now - p.getLong("at_contacts", 0) > 6 * HOUR) {
            part(c, "contacts", () -> contacts(c), Manifest.permission.READ_CONTACTS);
            part(c, "calendar", () -> calendar(c), Manifest.permission.READ_CALENDAR);
            part(c, "apps", () -> apps(c), Manifest.permission.INTERNET);
        }
    }

    interface Reader { JSONArray read() throws JSONException; }

    /** Reads one kind and sends it; remembers when it last went through. Any permission listed is enough. */
    private static void part(Context c, String kind, Reader r, String... perms) {
        boolean any = false;
        for (String perm : perms) any |= c.checkSelfPermission(perm) == PackageManager.PERMISSION_GRANTED;
        if (!any) return;
        try {
            JSONArray items = r.read();
            if (items != null && (items.length() > 0 || replaces(kind))) push(c, kind, items);
            Karu.prefs(c).edit().putLong("at_" + kind, System.currentTimeMillis()).apply();
        } catch (IOException | JSONException | RuntimeException ignored) {
            // tried again at the next run; the since-window covers the gap
        }
    }

    private static long since(SharedPreferences p, String kind, long now) {
        long last = p.getLong("at_" + kind, 0);
        return last == 0 ? now - 30 * DAY : Math.min(now - 3 * DAY, last - HOUR);
    }

    static void push(Context c, String kind, JSONArray items) throws IOException, JSONException {
        if (replaces(kind)) {   // the whole list in one go: it replaces
            Karu.postJson(c, "/phone/sync", new JSONObject().put("kind", kind).put("items", items), 60000);
            return;
        }
        for (int i = 0; i < items.length(); i += 500) {
            JSONArray batch = new JSONArray();
            for (int j = i; j < Math.min(items.length(), i + 500); j++) batch.put(items.get(j));
            Karu.postJson(c, "/phone/sync", new JSONObject().put("kind", kind).put("items", batch), 60000);
        }
    }

    private static boolean replaces(String kind) {
        return kind.equals("contacts") || kind.equals("calendar") || kind.equals("apps");
    }

    // ---------------- readers ----------------

    /** The apps with an icon in the launcher, for "open Spotify". */
    private static JSONArray apps(Context c) throws JSONException {
        PackageManager pm = c.getPackageManager();
        JSONArray out = new JSONArray();
        java.util.Set<String> seen = new java.util.HashSet<>();
        for (android.content.pm.ResolveInfo r : pm.queryIntentActivities(
                new android.content.Intent(android.content.Intent.ACTION_MAIN).addCategory(android.content.Intent.CATEGORY_LAUNCHER), 0)) {
            String pkg = r.activityInfo.packageName;
            if (pkg.equals(c.getPackageName()) || !seen.add(pkg)) continue;
            out.put(new JSONObject().put("pkg", pkg).put("label", r.loadLabel(pm).toString()));
        }
        return out;
    }

    @SuppressWarnings("MissingPermission")
    private static JSONArray location(Context c) throws JSONException {
        LocationManager lm = c.getSystemService(LocationManager.class);
        String prov = lm.getAllProviders().contains("fused") ? "fused"
                : lm.isProviderEnabled(LocationManager.GPS_PROVIDER) ? LocationManager.GPS_PROVIDER : LocationManager.NETWORK_PROVIDER;
        AtomicReference<Location> got = new AtomicReference<>();
        CountDownLatch done = new CountDownLatch(1);
        CancellationSignal cancel = new CancellationSignal();
        try {
            lm.getCurrentLocation(prov, cancel, c.getMainExecutor(), l -> { got.set(l); done.countDown(); });
            if (!done.await(30, TimeUnit.SECONDS)) cancel.cancel();
        } catch (InterruptedException | IllegalArgumentException ignored) {}
        Location l = got.get() != null ? got.get() : lm.getLastKnownLocation(prov);
        JSONArray out = new JSONArray();
        if (l == null || l.getTime() <= Karu.prefs(c).getLong("loc_ts", 0)) return out;
        Karu.prefs(c).edit().putLong("loc_ts", l.getTime()).apply();
        out.put(new JSONObject().put("lat", l.getLatitude()).put("lon", l.getLongitude())
                .put("acc", l.getAccuracy()).put("ts", l.getTime()));
        return out;
    }

    private static JSONArray sms(Context c, long since) throws JSONException {
        JSONArray out = new JSONArray();
        Map<String, String> names = new HashMap<>();
        try (Cursor q = c.getContentResolver().query(Telephony.Sms.CONTENT_URI,
                new String[]{"_id", "address", "body", "date", "type", "read"}, "date > ?",
                new String[]{String.valueOf(since)}, "date ASC")) {
            while (q != null && q.moveToNext()) {
                String addr = q.getString(1);
                if (!names.containsKey(addr)) names.put(addr, contactName(c.getContentResolver(), addr));
                out.put(new JSONObject().put("id", q.getLong(0)).put("address", addr).put("name", names.get(addr))
                        .put("body", trim(q.getString(2), 2000)).put("ts", q.getLong(3)).put("type", q.getInt(4))
                        .put("read", q.getInt(5) == 1));
            }
        }
        return out;
    }

    private static JSONArray calls(Context c, long since) throws JSONException {
        JSONArray out = new JSONArray();
        try (Cursor q = c.getContentResolver().query(CallLog.Calls.CONTENT_URI,
                new String[]{CallLog.Calls._ID, CallLog.Calls.NUMBER, CallLog.Calls.CACHED_NAME, CallLog.Calls.DATE,
                        CallLog.Calls.DURATION, CallLog.Calls.TYPE}, CallLog.Calls.DATE + " > ?",
                new String[]{String.valueOf(since)}, CallLog.Calls.DATE + " ASC")) {
            while (q != null && q.moveToNext())
                out.put(new JSONObject().put("id", q.getLong(0)).put("number", q.getString(1)).put("name", q.getString(2))
                        .put("ts", q.getLong(3)).put("duration", q.getLong(4)).put("type", q.getInt(5)));
        }
        return out;
    }

    private static JSONArray contacts(Context c) throws JSONException {
        Map<Long, JSONObject> people = new LinkedHashMap<>();
        ContentResolver cr = c.getContentResolver();
        try (Cursor q = cr.query(ContactsContract.CommonDataKinds.Phone.CONTENT_URI,
                new String[]{ContactsContract.CommonDataKinds.Phone.CONTACT_ID, ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME,
                        ContactsContract.CommonDataKinds.Phone.NUMBER}, null, null, null)) {
            while (q != null && q.moveToNext()) {
                JSONObject p = person(people, q.getLong(0), q.getString(1));
                String num = q.getString(2);
                if (num != null && !contains(p.getJSONArray("numbers"), num)) p.getJSONArray("numbers").put(num);
            }
        }
        try (Cursor q = cr.query(ContactsContract.CommonDataKinds.Email.CONTENT_URI,
                new String[]{ContactsContract.CommonDataKinds.Email.CONTACT_ID, ContactsContract.CommonDataKinds.Email.DISPLAY_NAME,
                        ContactsContract.CommonDataKinds.Email.ADDRESS}, null, null, null)) {
            while (q != null && q.moveToNext()) person(people, q.getLong(0), q.getString(1)).getJSONArray("emails").put(q.getString(2));
        }
        JSONArray out = new JSONArray();
        for (JSONObject p : people.values()) out.put(p);
        return out;
    }

    private static JSONObject person(Map<Long, JSONObject> people, long id, String name) throws JSONException {
        JSONObject p = people.get(id);
        if (p == null) {
            p = new JSONObject().put("id", id).put("name", name).put("numbers", new JSONArray()).put("emails", new JSONArray());
            people.put(id, p);
        }
        return p;
    }

    private static boolean contains(JSONArray a, String s) {
        String want = s.replaceAll("[^+0-9]", "");
        for (int i = 0; i < a.length(); i++) if (a.optString(i).replaceAll("[^+0-9]", "").equals(want)) return true;
        return false;
    }

    private static JSONArray calendar(Context c) throws JSONException {
        long now = System.currentTimeMillis();
        JSONArray out = new JSONArray();
        try (Cursor q = CalendarContract.Instances.query(c.getContentResolver(),
                new String[]{CalendarContract.Instances.EVENT_ID, CalendarContract.Instances.TITLE, CalendarContract.Instances.BEGIN,
                        CalendarContract.Instances.END, CalendarContract.Instances.ALL_DAY, CalendarContract.Instances.EVENT_LOCATION,
                        CalendarContract.Instances.CALENDAR_DISPLAY_NAME}, now - 7 * DAY, now + 60 * DAY)) {
            while (q != null && q.moveToNext())
                out.put(new JSONObject().put("id", q.getLong(0) + "-" + q.getLong(2)).put("title", q.getString(1))
                        .put("start", q.getLong(2)).put("end", q.getLong(3)).put("all_day", q.getInt(4) == 1)
                        .put("location", q.getString(5)).put("cal", q.getString(6)));
        }
        return out;
    }

    private static String contactName(ContentResolver cr, String number) {
        if (number == null || number.isEmpty()) return null;
        try (Cursor q = cr.query(Uri.withAppendedPath(ContactsContract.PhoneLookup.CONTENT_FILTER_URI, Uri.encode(number)),
                new String[]{ContactsContract.PhoneLookup.DISPLAY_NAME}, null, null, null)) {
            return q != null && q.moveToFirst() ? q.getString(0) : null;
        } catch (RuntimeException e) {   // no contacts permission
            return null;
        }
    }

    static String trim(String s, int n) { return s == null ? "" : s.length() > n ? s.substring(0, n) : s; }

    // ---------------- notifications: queued on disk, sent as soon as the server answers ----------------

    static void queue(Context c, JSONObject item) {
        synchronized (OUTBOX) {
            File f = new File(c.getFilesDir(), "outbox.jsonl");
            if (f.length() > 2_000_000) return;   // a long time offline: keep what's queued, drop the rest
            try (FileOutputStream o = new FileOutputStream(f, true)) {
                o.write((item.toString() + "\n").getBytes(StandardCharsets.UTF_8));
            } catch (IOException ignored) {}
        }
    }

    static void flushOutbox(Context c) {
        synchronized (OUTBOX) {
            File f = new File(c.getFilesDir(), "outbox.jsonl");
            if (!f.exists() || f.length() == 0 || !Karu.configured(c)) return;
            try {
                JSONArray items = new JSONArray();
                for (String line : Files.readAllLines(f.toPath(), StandardCharsets.UTF_8)) {
                    try { if (!line.isEmpty()) items.put(new JSONObject(line)); } catch (JSONException bad) { /* half-written */ }
                }
                push(c, "notification", items);
                f.delete();
            } catch (IOException | JSONException ignored) {
                // kept for the next try
            }
        }
    }
}
