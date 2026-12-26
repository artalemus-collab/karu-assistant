package net.karu.phone;

import android.os.Handler;
import android.os.Looper;
import android.view.View;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;
import java.util.TimeZone;

/** The home server at a glance (/phone/server): problems, numbers, services, containers, recent alerts. */
final class ServerPage extends Page {
    private final Handler tick = new Handler(Looper.getMainLooper());
    private final Runnable again = this::load;
    private LinearLayout body;
    private TextView status;

    ServerPage(TalkActivity a) { super(a); }

    @Override
    View build() {
        ScrollView sv = new ScrollView(a);
        LinearLayout root = Ui.vbox(a);
        root.addView(Ui.header(a, "Server", "↻", v -> load()));
        status = Ui.text(a, "Loading…", 14, Ui.DIM);
        root.addView(status);
        body = Ui.vbox(a);
        root.addView(body);
        sv.addView(root);
        return sv;
    }

    @Override
    void shown() { load(); }

    @Override
    void hidden() { tick.removeCallbacks(again); }

    private void load() {
        tick.removeCallbacks(again);
        bg(() -> Karu.getJson(a, "/phone/server"), this::show, m -> status.setText(m));
        tick.postDelayed(again, 30000);
    }

    private void show(JSONObject s) {
        status.setText("");
        body.removeAllViews();
        JSONArray probs = s.optJSONArray("problems");
        LinearLayout top = Ui.card(a);
        if (probs == null || probs.length() == 0) {
            top.addView(Ui.text(a, "✓ All good", 20, Ui.GREEN));
        } else {
            for (int i = 0; i < probs.length(); i++) {
                JSONObject p = probs.optJSONObject(i);
                top.addView(Ui.text(a, "● " + p.optString("title"), 17, "bad".equals(p.optString("level")) ? Ui.RED : Ui.ORANGE));
                top.addView(Ui.text(a, p.optString("body"), 13, Ui.DIM));
            }
        }
        body.addView(top);

        LinearLayout nums = Ui.card(a);
        JSONObject disk = s.optJSONObject("disk"), mem = s.optJSONObject("memory");
        JSONArray load = s.optJSONArray("load");
        nums.addView(Ui.row(a, level(disk.optInt("pct"), 85, 90), "Disk", disk.optInt("pct") + "% · " + gb(disk.optLong("total") - disk.optLong("used")) + " free"));
        nums.addView(Ui.row(a, level(mem.optInt("pct"), 90, 95), "Memory", mem.optInt("pct") + "% of " + gb(mem.optLong("total"))));
        if (load != null) nums.addView(Ui.row(a, 0, "Load", load.optDouble(0) + " (" + s.optInt("cpus") + " cores)"));
        if (!s.isNull("temp")) nums.addView(Ui.row(a, level(s.optInt("temp"), 75, 85), "Temperature", s.optInt("temp") + " °C"));
        nums.addView(Ui.row(a, 0, "Up for", days(s.optLong("uptime_s"))));
        JSONArray models = s.optJSONArray("models");
        nums.addView(Ui.row(a, 0, "AI models loaded", models == null ? "?" : models.length() == 0 ? "none" : join(models)));
        JSONObject auto = s.optJSONObject("automations");
        if (auto != null) nums.addView(Ui.row(a, auto.optBoolean("running") ? Ui.GREEN : Ui.RED, "Automations",
                (auto.optBoolean("running") ? "running" : "stopped") + (auto.optInt("errors_24h") > 0 ? " · " + auto.optInt("errors_24h") + " errors today" : "")));
        body.addView(nums);

        body.addView(Ui.heading(a, "Services"));
        LinearLayout svc = Ui.card(a);
        JSONArray ss = s.optJSONArray("services");
        for (int i = 0; ss != null && i < ss.length(); i++) {
            JSONObject x = ss.optJSONObject(i);
            boolean ok = "active".equals(x.optString("active"));
            svc.addView(Ui.row(a, ok ? Ui.GREEN : Ui.RED, x.optString("name"), x.optString("active")));
        }
        body.addView(svc);

        JSONArray cs = s.optJSONArray("containers");
        int up = 0;
        for (int i = 0; cs != null && i < cs.length(); i++) if ("running".equals(cs.optJSONObject(i).optString("state"))) up++;
        body.addView(Ui.heading(a, "Containers · " + up + " of " + (cs == null ? 0 : cs.length()) + " running"));
        LinearLayout con = Ui.card(a);
        for (int i = 0; cs != null && i < cs.length(); i++) {
            JSONObject x = cs.optJSONObject(i);
            boolean run = "running".equals(x.optString("state"));
            String h = x.optString("health");
            int dot = !run ? Ui.RED : "unhealthy".equals(h) ? Ui.RED : "starting".equals(h) ? Ui.ORANGE : Ui.GREEN;
            con.addView(Ui.row(a, dot, x.optString("name"), x.optString("status").replaceAll("\\s*\\((healthy)\\)", "")));
        }
        body.addView(con);

        JSONArray recent = s.optJSONArray("recent");
        if (recent != null && recent.length() > 0) {
            LinearLayout hd = Ui.hbox(a);
            hd.addView(Ui.heading(a, "Recent alerts"), new LinearLayout.LayoutParams(0, -2, 1));
            android.widget.Button all = Ui.button(a, "Clear all", false);
            all.setOnClickListener(v -> bg(() -> Karu.request(a, "DELETE", "/phone/notes?tab=server", null, null, 15000),
                    r -> { AlertService.cancel(a, null); status.setText("Cleared the alerts."); load(); }, m -> status.setText(m)));
            hd.addView(all);
            body.addView(hd);
            LinearLayout rc = Ui.card(a);
            SimpleDateFormat f = new SimpleDateFormat("d MMM HH:mm", Locale.UK);
            f.setTimeZone(TimeZone.getDefault());
            for (int i = 0; i < recent.length(); i++) {
                JSONObject n = recent.optJSONObject(i);
                String lv = n.optString("level");
                LinearLayout row = Ui.row(a, "bad".equals(lv) ? Ui.RED : "ok".equals(lv) ? Ui.GREEN : Ui.ORANGE, n.optString("title"),
                        f.format(new Date((long) (n.optDouble("ts") * 1000))));
                TextView x = Ui.text(a, "✕", 18, Ui.DIM);   // remove this one, here and from the phone's notifications
                x.setGravity(android.view.Gravity.CENTER);
                x.setContentDescription("Remove " + n.optString("title"));
                x.setOnClickListener(v -> bg(() -> Karu.request(a, "DELETE", "/phone/notes/" + n.optLong("id"), null, null, 15000),
                        r -> { AlertService.cancel(a, n); load(); }, m -> load()));
                row.addView(x, new LinearLayout.LayoutParams(Ui.dp(a, 44), Ui.dp(a, 40)));
                rc.addView(row);
            }
            body.addView(rc);
        }
    }

    private static int level(int v, int warn, int bad) { return v >= bad ? Ui.RED : v >= warn ? Ui.ORANGE : Ui.GREEN; }

    private static String gb(long bytes) { return Math.round(bytes / 1e9) + " GB"; }

    private static String days(long s) {
        long d = s / 86400, h = s % 86400 / 3600;
        return d > 0 ? d + " days " + h + " h" : h + " h " + s % 3600 / 60 + " min";
    }

    private static String join(JSONArray a) {
        StringBuilder b = new StringBuilder();
        for (int i = 0; i < a.length(); i++) b.append(i > 0 ? ", " : "").append(a.optString(i));
        return b.toString();
    }
}
