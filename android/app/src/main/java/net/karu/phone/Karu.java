package net.karu.phone;

import android.content.Context;
import android.content.SharedPreferences;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

/** The Karu server (taskd/api.py) and the app's settings. Every call blocks: run them off the main thread. */
final class Karu {
    static final String DEFAULT_URL = BuildConfig.KARU_URL;

    private Karu() {}

    static SharedPreferences prefs(Context c) {
        return c.getApplicationContext().getSharedPreferences("karu", Context.MODE_PRIVATE);
    }

    static String url(Context c) {
        String u = prefs(c).getString("url", DEFAULT_URL).trim();
        return u.endsWith("/") ? u.substring(0, u.length() - 1) : u;
    }

    static boolean configured(Context c) {
        return !prefs(c).getString("token", "").isEmpty();
    }

    static class AuthException extends IOException {
        AuthException() { super("The server refused the token. Check it in Settings."); }
    }

    /** The server said no: code and its own explanation ("no Immich key yet"). */
    static class HttpError extends IOException {
        final int code;
        HttpError(int code, String why) { super(why); this.code = code; }
    }

    private static HttpURLConnection open(Context c, String method, String path, int readTimeoutMs, String... headers) throws IOException {
        HttpURLConnection h = (HttpURLConnection) new URL(url(c) + path).openConnection();
        h.setRequestMethod(method);
        h.setConnectTimeout(10000);
        h.setReadTimeout(readTimeoutMs);
        h.setRequestProperty("X-Token", prefs(c).getString("token", ""));
        h.setRequestProperty("X-Profile", "owner");   // this app's music profile (what it likes, skips, downgrades is the owner's); the iPhone app is "partner", the dashboard "home"
        for (int i = 0; i + 1 < headers.length; i += 2) h.setRequestProperty(headers[i], headers[i + 1]);
        return h;
    }

    /** Throws the server's no (AuthException, HttpError) as an exception. */
    private static void check(HttpURLConnection h) throws IOException {
        int code = h.getResponseCode();
        if (code == 401) throw new AuthException();
        if (code >= 400) {
            String why = "Server error " + code;
            try (InputStream e = h.getErrorStream()) {
                if (e != null) why = new JSONObject(new String(readAll(e), StandardCharsets.UTF_8)).optString("detail", why);
            } catch (IOException | JSONException ignored) {}
            throw new HttpError(code, why);
        }
    }

    /** headers: name, value, name, value, ... */
    static byte[] request(Context c, String method, String path, String type, byte[] body, int readTimeoutMs, String... headers) throws IOException {
        HttpURLConnection h = open(c, method, path, readTimeoutMs, headers);
        try {
            if (body != null) {
                h.setDoOutput(true);
                h.setRequestProperty("Content-Type", type);
                h.setFixedLengthStreamingMode(body.length);
                try (OutputStream o = h.getOutputStream()) { o.write(body); }
            }
            check(h);
            try (InputStream in = h.getInputStream()) { return readAll(in); }
        } finally {
            h.disconnect();
        }
    }

    interface Line { void on(JSONObject line) throws IOException; }

    /** Like request(), for a reply that comes a JSON object per line (/phone/talk with X-Phone-Stream): each line is
     *  passed on as it arrives, and the last one returned. A plain one-object reply is one line too. */
    static JSONObject lines(Context c, String path, String type, byte[] body, int readTimeoutMs, Line each, String... headers) throws IOException {
        HttpURLConnection h = open(c, "POST", path, readTimeoutMs, headers);
        try {
            h.setDoOutput(true);
            h.setRequestProperty("Content-Type", type);
            h.setFixedLengthStreamingMode(body.length);
            try (OutputStream o = h.getOutputStream()) { o.write(body); }
            check(h);
            JSONObject last = null;
            try (java.io.BufferedReader in = new java.io.BufferedReader(new java.io.InputStreamReader(h.getInputStream(), StandardCharsets.UTF_8))) {
                for (String ln; (ln = in.readLine()) != null; ) {
                    if (ln.trim().isEmpty()) continue;
                    last = parse(ln.getBytes(StandardCharsets.UTF_8));
                    each.on(last);
                }
            }
            if (last == null) throw new IOException("Bad reply from the server");
            return last;
        } finally {
            h.disconnect();
        }
    }

    /** POSTs body as it is read (length -1 if unknown), never all of it in memory: drive files can be big. */
    static JSONObject upload(Context c, String path, String type, InputStream body, long length, int readTimeoutMs) throws IOException {
        HttpURLConnection h = open(c, "POST", path, readTimeoutMs);
        try {
            h.setDoOutput(true);
            h.setRequestProperty("Content-Type", type);
            if (length >= 0) h.setFixedLengthStreamingMode(length);
            else h.setChunkedStreamingMode(65536);
            try (OutputStream o = h.getOutputStream()) { copy(body, o); }
            check(h);
            try (InputStream in = h.getInputStream()) { return parse(readAll(in)); }
        } finally {
            h.disconnect();
        }
    }

    /** GETs path into the file `to` (through a .part file, so a broken download never looks finished). */
    static void download(Context c, String path, File to, int readTimeoutMs) throws IOException {
        HttpURLConnection h = open(c, "GET", path, readTimeoutMs);
        File part = new File(to.getPath() + ".part");
        try {
            check(h);
            try (InputStream in = h.getInputStream(); OutputStream o = new FileOutputStream(part)) { copy(in, o); }
            if (!part.renameTo(to)) throw new IOException("Couldn't save the file on the phone");
        } finally {
            h.disconnect();
            if (part.exists() && !part.delete()) part.deleteOnExit();
        }
    }

    static void copy(InputStream in, OutputStream out) throws IOException {
        byte[] b = new byte[65536];
        for (int n; (n = in.read(b)) > 0; ) out.write(b, 0, n);
    }

    static JSONObject postJson(Context c, String path, JSONObject body, int readTimeoutMs) throws IOException {
        byte[] r = request(c, "POST", path, "application/json", body.toString().getBytes(StandardCharsets.UTF_8), readTimeoutMs);
        return parse(r);
    }

    static JSONObject getJson(Context c, String path) throws IOException {
        return parse(request(c, "GET", path, null, null, 20000));
    }

    static JSONObject parse(byte[] r) throws IOException {
        try {
            return new JSONObject(new String(r, StandardCharsets.UTF_8));
        } catch (JSONException e) {
            throw new IOException("Bad reply from the server");
        }
    }

    static byte[] readAll(InputStream in) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] b = new byte[16384];
        for (int n; (n = in.read(b)) > 0; ) out.write(b, 0, n);
        return out.toByteArray();
    }
}
