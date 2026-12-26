package net.karu.phone;

import android.app.PendingIntent;
import android.appwidget.AppWidgetManager;
import android.appwidget.AppWidgetProvider;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.widget.RemoteViews;

import org.json.JSONObject;

/**
 * The home-screen widget: the temperature at home (the house's weather station; the forecast's when it's silent),
 * the forecast in a line, the next event, and Karu's face, a tap on which starts a call with him (CallActivity, as
 * the power button held does). A tap anywhere else opens the app. From /phone/glance, every 30 min (Android's
 * shortest) and whenever Karu's app comes to the front (refresh()).
 */
public class KaruWidget extends AppWidgetProvider {

    @Override
    public void onUpdate(Context c, AppWidgetManager m, int[] ids) {
        PendingResult done = goAsync();   // (the network, off the main thread; Android allows ~10 s)
        Context app = c.getApplicationContext();
        new Thread(() -> {
            try { paint(app, m, ids, load(app)); }
            finally { done.finish(); }
        }).start();
    }

    /** Karu's app is open: the widget catches up too. */
    static void refresh(Context c) {
        AppWidgetManager m = AppWidgetManager.getInstance(c);
        int[] ids = m.getAppWidgetIds(new ComponentName(c, KaruWidget.class));
        if (ids.length == 0) return;
        c.sendBroadcast(new Intent(c, KaruWidget.class).setAction(AppWidgetManager.ACTION_APPWIDGET_UPDATE)
                .putExtra(AppWidgetManager.EXTRA_APPWIDGET_IDS, ids));
    }

    private static JSONObject load(Context c) {
        if (!Karu.configured(c)) return null;
        try { return Karu.getJson(c, "/phone/glance"); }
        catch (Exception e) { return null; }
    }

    private static void paint(Context c, AppWidgetManager m, int[] ids, JSONObject g) {
        RemoteViews v = new RemoteViews(c.getPackageName(), R.layout.widget_karu);
        int flags = PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE;
        v.setOnClickPendingIntent(R.id.widget_root, PendingIntent.getActivity(c, 0,
                new Intent(c, TalkActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), flags));
        v.setOnClickPendingIntent(R.id.widget_talk, PendingIntent.getActivity(c, 1,
                new Intent(c, CallActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), flags));
        if (g == null) {
            v.setTextViewText(R.id.widget_temp, Karu.configured(c) ? "Karu" : "Set up Karu");
            v.setTextViewText(R.id.widget_outside, Karu.configured(c) ? "Can't reach Karu right now" : "Tap to open the app");
            v.setTextViewText(R.id.widget_next, "");
        } else {
            JSONObject home = g.optJSONObject("home"), w = g.optJSONObject("weather"), next = g.optJSONObject("next");
            String temp = home != null ? "🏠 " + fmt(home.optDouble("temp")) + "°"
                    : w != null ? w.optString("icon", "") + " " + w.optInt("temp") + "°" : "–";
            v.setTextViewText(R.id.widget_temp, temp);
            v.setTextViewText(R.id.widget_outside, w == null ? "" : (home != null ? "Outside " + w.optString("icon", "") + " " + w.optInt("temp") + "°, " : "")
                    + w.optString("text", "") + " · " + w.optInt("low") + "–" + w.optInt("high") + "°");
            v.setTextViewText(R.id.widget_next, next == null ? "Nothing on the calendar" : next.optString("when") + " · " + next.optString("title"));
        }
        m.updateAppWidget(ids, v);
    }

    private static String fmt(double t) {
        return Double.isNaN(t) ? "–" : String.format(java.util.Locale.ROOT, "%.1f", t);
    }
}
