package net.karu.phone;

import android.content.Intent;
import android.net.Uri;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

/** Home Assistant through Karu (/phone/home): who's home, weather, sensors, and switches by room. */
final class HomePage extends Page {
    private static final String HA_APP = "io.homeassistant.companion.android";
    private LinearLayout body;
    private TextView status;

    HomePage(TalkActivity a) { super(a); }

    @Override
    View build() {
        ScrollView sv = new ScrollView(a);
        LinearLayout root = Ui.vbox(a);
        root.addView(Ui.header(a, "Home", "↻", v -> load()));
        status = Ui.text(a, "Loading…", 14, Ui.DIM);
        root.addView(status);
        body = Ui.vbox(a);
        root.addView(body);
        Button open = Ui.button(a, "Open Home Assistant", false);
        open.setOnClickListener(v -> {
            Intent i = a.getPackageManager().getLaunchIntentForPackage(HA_APP);
            a.startActivity(i != null ? i : new Intent(Intent.ACTION_VIEW, Uri.parse(BuildConfig.HA_URL)));
        });
        root.addView(open);
        sv.addView(root);
        return sv;
    }

    @Override
    void shown() { load(); }

    private void load() {
        bg(() -> Karu.getJson(a, "/phone/home"), this::show, m -> status.setText(m));
    }

    private void show(JSONObject h) {
        status.setText("");
        body.removeAllViews();
        LinearLayout top = Ui.card(a);
        JSONArray people = h.optJSONArray("people");
        for (int i = 0; people != null && i < people.length(); i++) {
            JSONObject p = people.optJSONObject(i);
            top.addView(Ui.row(a, p.optBoolean("home") ? Ui.GREEN : Ui.DIM, p.optString("name"), p.optString("state")));
        }
        JSONObject w = h.optJSONObject("weather");
        if (w != null) top.addView(Ui.row(a, 0, "Weather", (w.isNull("temp") ? "" : Math.round(w.optDouble("temp")) + "° ")
                + w.optString("state") + (w.isNull("humidity") ? "" : " · " + w.optInt("humidity") + "%")));
        JSONObject sun = h.optJSONObject("sun");
        if (sun != null && sun.has("rise")) top.addView(Ui.row(a, 0, "Sun", "↑ " + sun.optString("rise") + "   ↓ " + sun.optString("set")));
        body.addView(top);

        JSONArray areas = h.optJSONArray("areas");
        if (areas == null || areas.length() == 0) {
            LinearLayout none = Ui.card(a);
            none.addView(Ui.text(a, "No lights or switches in Home Assistant yet. Add devices there and they show up here, by room.", 14, Ui.DIM));
            body.addView(none);
        }
        for (int i = 0; areas != null && i < areas.length(); i++) {
            JSONObject ar = areas.optJSONObject(i);
            body.addView(Ui.heading(a, ar.optString("name")));
            LinearLayout card = Ui.card(a);
            JSONArray es = ar.optJSONArray("entities");
            for (int j = 0; es != null && j < es.length(); j++) card.addView(device(es.optJSONObject(j)));
            body.addView(card);
        }

        JSONArray sensors = h.optJSONArray("sensors");
        if (sensors != null && sensors.length() > 0) {
            body.addView(Ui.heading(a, "Sensors"));
            LinearLayout card = Ui.card(a);
            for (int i = 0; i < sensors.length(); i++) {
                JSONObject x = sensors.optJSONObject(i);
                card.addView(Ui.row(a, 0, x.optString("name"), x.optString("value")));
            }
            body.addView(card);
        }
    }

    private View device(JSONObject e) {
        String d = e.optString("domain"), detail = e.optString("detail");
        boolean on = e.optBoolean("on");
        String value = (detail.isEmpty() ? "" : detail + "  ") + (d.equals("scene") || d.equals("script") ? "▶" : on ? "ON" : "off");
        LinearLayout r = Ui.row(a, on ? Ui.ACCENT : Ui.DIM, e.optString("name"), value);
        if (!d.equals("climate")) r.setOnClickListener(v -> {
            ((TextView) r.getChildAt(r.getChildCount() - 1)).setText("…");
            bg(() -> Karu.postJson(a, "/phone/home/toggle", new JSONObject().put("id", e.optString("id")), 15000),
                    ok -> r.postDelayed(this::load, 700), m -> status.setText(m));
        });
        return r;
    }
}
