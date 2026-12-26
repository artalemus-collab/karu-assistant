package net.karu.phone;

import android.app.Activity;
import android.content.Intent;
import android.database.Cursor;
import android.net.Uri;
import android.os.Bundle;
import android.provider.OpenableColumns;
import android.widget.TextView;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.List;
import java.util.Locale;

/**
 * "Send to Karu" in the share sheet: the photos go to the server (data/phone_photos). Also "Save to Karu drive" (the
 * DriveShare alias in the manifest, any kind of file): into the drive's Phone folder, see FilesPage.
 */
public class ShareActivity extends Activity {
    static final String DRIVE_FOLDER = "/Phone";
    private TextView msg;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        msg = new TextView(this);
        msg.setTextSize(16);
        int p = Math.round(24 * getResources().getDisplayMetrics().density);
        msg.setPadding(p, p, p, p);
        setContentView(msg);
        if (!Karu.configured(this)) { done("Set up Karu first (open the app)."); return; }
        List<Uri> uris = uris(getIntent());
        if (getComponentName().getClassName().endsWith(".DriveShare")) { toDrive(uris); return; }
        if (uris.isEmpty()) { done("Nothing to send."); return; }
        msg.setText("Sending " + uris.size() + (uris.size() == 1 ? " photo" : " photos") + " to Karu…");
        new Thread(() -> {
            int sent = 0;
            String err = null;
            for (Uri u : uris) {
                try (InputStream in = getContentResolver().openInputStream(u)) {
                    if (in == null) continue;
                    byte[] data = Karu.readAll(in);
                    Karu.request(this, "POST", "/phone/photo?name=" + URLEncoder.encode(name(u), StandardCharsets.UTF_8.name()),
                            "application/octet-stream", data, 120000);
                    sent++;
                } catch (IOException | SecurityException e) {
                    err = e.getMessage();
                }
            }
            String text = sent == uris.size() ? "Sent to Karu." : "Sent " + sent + " of " + uris.size() + (err != null ? ": " + err : ".");
            runOnUiThread(() -> done(text));
        }).start();
    }

    private void toDrive(List<Uri> uris) {
        String text = getIntent().getStringExtra(Intent.EXTRA_TEXT);
        if (uris.isEmpty() && (text == null || text.isEmpty())) { done("Nothing to save."); return; }
        msg.setText("Saving to your drive…");
        new Thread(() -> {
            String r;
            if (!uris.isEmpty()) r = FilesPage.upload(this, uris, DRIVE_FOLDER, m -> runOnUiThread(() -> msg.setText(m)));
            else try {   // shared text or a link: a .txt file
                String subject = getIntent().getStringExtra(Intent.EXTRA_SUBJECT);
                String name = (subject != null && !subject.isEmpty() ? subject.replaceAll("[\\\\/:*?\"<>|]+", "-") : "Shared text")
                        + new SimpleDateFormat(" yyyy-MM-dd HH.mm", Locale.US).format(new Date()) + ".txt";
                byte[] b = text.getBytes(StandardCharsets.UTF_8);
                Karu.upload(this, "/phone/files/upload?path=" + URLEncoder.encode(DRIVE_FOLDER, StandardCharsets.UTF_8.name())
                        + "&name=" + URLEncoder.encode(name, StandardCharsets.UTF_8.name()), "text/plain", new ByteArrayInputStream(b), b.length, 60000);
                r = "Saved " + name + ".";
            } catch (IOException e) {
                r = e.getMessage();
            }
            String shown = r + " (Drive › Phone)";
            runOnUiThread(() -> done(shown));
        }).start();
    }

    private void done(String text) {
        msg.setText(text);
        msg.postDelayed(this::finish, 1500);
    }

    @SuppressWarnings("deprecation")
    private static List<Uri> uris(Intent i) {
        List<Uri> out = new ArrayList<>();
        if (Intent.ACTION_SEND.equals(i.getAction())) {
            Uri u = i.getParcelableExtra(Intent.EXTRA_STREAM);
            if (u != null) out.add(u);
        } else if (Intent.ACTION_SEND_MULTIPLE.equals(i.getAction())) {
            ArrayList<Uri> us = i.getParcelableArrayListExtra(Intent.EXTRA_STREAM);
            if (us != null) out.addAll(us);
        }
        return out;
    }

    private String name(Uri u) {
        try (Cursor q = getContentResolver().query(u, new String[]{OpenableColumns.DISPLAY_NAME}, null, null, null)) {
            if (q != null && q.moveToFirst() && q.getString(0) != null) return q.getString(0);
        } catch (RuntimeException ignored) {}
        return "photo.jpg";
    }
}
