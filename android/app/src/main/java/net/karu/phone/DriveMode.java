package net.karu.phone;

import android.app.KeyguardManager;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.ActivityInfo;
import android.graphics.PixelFormat;
import android.graphics.drawable.GradientDrawable;
import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.os.SystemClock;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowManager;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/**
 * Car drive mode, like a car's dashboard, drawn through ControlService's accessibility overlay over whatever app is up
 * (Maps, YouTube, ...), in Maps' night colours: a slim rail docked to the right edge (or the left: the menu's "Bar to the left") with
 * Menu, Talk (a call with Karu), pause/next while the phone plays and Full map (the rail shrinks to its Menu key).
 * Android gives an app no way to keep Maps out from under it on a phone (split screen and launch bounds are the
 * system's, or freeform windows'), so the rail is as small as it can be and on the side Maps' banner and ETA card
 * aren't. Menu covers the whole screen with big tiles: Map (DriveActivity asks "Where are we going?", and Maps
 * navigates), Music (DriveActivity asks what music), YouTube, Talk to Karu, Phone, WhatsApp, Full map, Bar to the left/right,
 * End drive; and big back/pause/next while music plays.
 * It starts when the phone has been held sideways for a few seconds while Karu's own app is on the screen (after a
 * short "Drive mode…" countdown you can wave off; setting "drive_auto"), or by hand (the "Drive" shortcut, Settings).
 * While it's on the screen stays sideways (the rail asks for landscape), until End. The tilt is read only while the
 * screen is on and drive mode is off, and voice control is on.
 */
final class DriveMode implements SensorEventListener {
    private static final long SIDEWAYS_MS = 4000, COUNTDOWN_MS = 5000, REARM_MS = 10_000;
    static final String MAPS = "com.google.android.apps.maps", YOUTUBE = "com.google.android.youtube", WHATSAPP = "com.whatsapp";

    private static DriveMode self;   // (main thread only)
    private final Context c;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final SensorManager sm;
    private boolean listening, driving, armed = true, offered, mini;   // mini: the map full screen, only Menu on the side
    private float gx, gy, gz = 9.8f;
    private long sidewaysSince, notSidewaysSince;
    private WindowManager wm;
    private View bar, menu, offer;
    private TextView talkKey, playKey, nextKey, clock, nowSong, nowPlay;
    private LinearLayout nowRow;
    private final Runnable tick = this::refresh;
    private final Runnable go = () -> { hideOffer(); if (!driving) begin(); };
    private final BroadcastReceiver screen = new BroadcastReceiver() {
        @Override public void onReceive(Context x, Intent i) { listen(); }
    };

    private DriveMode(Context c) {
        this.c = c;
        sm = c.getSystemService(SensorManager.class);
    }

    // ---------------- for the others ----------------

    /** Voice control is on (ControlService connected): watch the tilt from now on. */
    static void watch(Context service) {
        if (self != null) return;
        self = new DriveMode(service);
        IntentFilter f = new IntentFilter(Intent.ACTION_SCREEN_ON);
        f.addAction(Intent.ACTION_SCREEN_OFF);
        f.addAction(Intent.ACTION_USER_PRESENT);
        service.registerReceiver(self.screen, f, Context.RECEIVER_NOT_EXPORTED);
        self.listen();
    }

    /** Voice control is off: no overlay to draw, so no drive mode. */
    static void unwatch() {
        DriveMode d = self;
        if (d == null) return;
        self = null;
        d.stop();
        d.hideOffer();
        if (d.listening) d.sm.unregisterListener(d);
        d.listening = false;
        try { d.c.unregisterReceiver(d.screen); } catch (IllegalArgumentException ignored) {}
    }

    /** By hand (the shortcut, Settings). False: voice control isn't on, so nothing can float over Maps. */
    static boolean start() {
        DriveMode d = self;
        if (d == null) return false;
        d.main.post(() -> { d.hideOffer(); if (!d.driving) d.begin(); });
        return true;
    }

    static void end() {
        DriveMode d = self;
        if (d != null) d.main.post(d::stop);
    }

    static boolean active() { DriveMode d = self; return d != null && d.driving; }

    /** The setting changed: start or stop reading the tilt. */
    static void settingChanged() {
        DriveMode d = self;
        if (d != null) d.main.post(d::listen);
    }

    // ---------------- the tilt ----------------

    private boolean auto() { return Karu.prefs(c).getBoolean("drive_auto", true) && Karu.configured(c); }

    private void listen() {
        boolean on = c.getSystemService(PowerManager.class).isInteractive() && !driving && auto();
        if (on == listening) return;
        Sensor acc = sm.getDefaultSensor(Sensor.TYPE_ACCELEROMETER);
        if (on && acc != null) {
            sidewaysSince = 0;
            notSidewaysSince = SystemClock.elapsedRealtime();
            listening = sm.registerListener(this, acc, SensorManager.SENSOR_DELAY_NORMAL, 500_000, main);
        } else if (!on) {
            sm.unregisterListener(this);
            listening = false;
            if (offered) hideOffer();
        }
    }

    @Override
    public void onSensorChanged(SensorEvent e) {
        gx += 0.2f * (e.values[0] - gx);   // gravity: the slow part of it
        gy += 0.2f * (e.values[1] - gy);
        gz += 0.2f * (e.values[2] - gz);
        long now = SystemClock.elapsedRealtime();
        boolean sideways = Math.abs(gx) > 7f && Math.abs(gy) < 4f && Math.abs(gz) < 7f;
        if (sideways) { if (sidewaysSince == 0) sidewaysSince = now; notSidewaysSince = 0; }
        else { sidewaysSince = 0; if (notSidewaysSince == 0) notSidewaysSince = now; }
        if (driving) return;
        if (!armed && notSidewaysSince > 0 && now - notSidewaysSince > REARM_MS) armed = true;
        if (offered && sidewaysSince == 0) { hideOffer(); return; }   // put down again: never mind
        if (armed && !offered && sidewaysSince > 0 && now - sidewaysSince > SIDEWAYS_MS) {
            String why = whyNot();
            if (why == null) showOffer();
            else report(c, why);
        }
    }

    @Override public void onAccuracyChanged(Sensor s, int accuracy) {}

    /** Only while Karu's own app is on the screen (not over other apps or the home screen), not over a locked screen,
     *  nor while a video plays sideways or a call is going. */
    private String whyNot() {
        if (!auto()) return "switched off in Settings";
        if (ControlService.windows() == null) return "no overlay window (voice control not connected)";
        if (c.getSystemService(KeyguardManager.class).isKeyguardLocked()) return "screen locked";
        String front = ControlService.front();
        if (!c.getPackageName().equals(front)) return "Karu not in front: " + (front.isEmpty() ? "(unknown)" : front);
        if (FloatCall.active()) return "a call is on";
        String media = Actions.mediaState(c);
        if (media.startsWith("playing:") && !media.equals("playing:Karu")) return "a video or other app is playing: " + media;
        return null;
    }

    private static long reported;

    /** Why drive mode didn't come, to the server's data/drive_status.log (once a minute at most): what's wrong is
     *  seen there, not guessed ("drive mode doesn't start when the screen gets horizontal"). */
    static void report(Context c, String why) {
        long now = SystemClock.elapsedRealtime();
        if (reported != 0 && now - reported < 60_000) return;
        reported = now;
        Context app = c.getApplicationContext();
        new Thread(() -> {
            try {
                Karu.postJson(app, "/phone/drive-status", new org.json.JSONObject().put("version", BuildConfig.VERSION_NAME).put("why", why)
                        .put("front", ControlService.front()).put("media", Actions.mediaState(app)), 10_000);
            } catch (Exception ignored) {}
        }).start();
    }

    /** Is the tilt being watched? (No: voice control isn't connected, so nothing can float over Maps.) */
    static boolean watching() { return self != null; }

    private void showOffer() {
        wm = ControlService.windows();
        if (wm == null) return;
        LinearLayout box = Ui.hbox(c);
        GradientDrawable bg = Ui.round(c, 0xF0141A3A, 22);
        bg.setStroke(Ui.dp(c, 1), 0x66FFD54A);
        box.setBackground(bg);
        box.setPadding(Ui.dp(c, 18), Ui.dp(c, 10), Ui.dp(c, 10), Ui.dp(c, 10));
        TextView t = Ui.text(c, "🚗  Drive mode in a moment…", 17, Ui.TEXT);
        box.addView(t, new LinearLayout.LayoutParams(-2, -2));
        box.addView(pill("Start", true, v -> { main.removeCallbacks(go); go.run(); }));
        box.addView(pill("Not now", false, v -> { armed = false; hideOffer(); }));
        WindowManager.LayoutParams lp = new WindowManager.LayoutParams(-2, -2, WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE, PixelFormat.TRANSLUCENT);
        lp.gravity = Gravity.TOP | Gravity.CENTER_HORIZONTAL;
        lp.y = Ui.dp(c, 24);
        try { wm.addView(box, lp); } catch (RuntimeException e) { return; }
        offer = box;
        offered = true;
        main.postDelayed(go, COUNTDOWN_MS);
    }

    private void hideOffer() {
        main.removeCallbacks(go);
        offered = false;
        if (offer != null) try { wm.removeView(offer); } catch (RuntimeException ignored) {}
        offer = null;
    }

    // ---------------- driving ----------------

    /** The look, close to Maps' night mode, so it reads as part of the screen: dark slate, light text, gold only as an accent. */
    static final int NIGHT = 0xEB161C24, KEY = 0x1FFFFFFF, KEY_EDGE = 0x24FFFFFF, GOLD = Ui.ACCENT, LIGHT = 0xFFE8EAED, END_RED = 0xFFFF7A8A;

    /** Which edge the rail is docked to: the right by default, where it covers neither Maps' turn banner nor its ETA card
     *  (in landscape both are on the left). The menu's "Move bar" swaps it. */
    static boolean onRight(Context c) { return Karu.prefs(c).getBoolean("drive_right", true); }

    private void begin() {
        wm = ControlService.windows();
        if (wm == null) return;
        driving = true;
        armed = false;
        mini = false;
        listen();
        showBar();
        if (!driving) return;
        Intent maps = c.getPackageManager().getLaunchIntentForPackage(MAPS);
        if (maps != null) ControlService.launch(c, maps);   // the map behind, ready
        main.postDelayed(this::showMenu, maps != null ? 900 : 0);   // and the menu over it, to pick from
    }

    private void askWhere() {
        if (driving) ControlService.launch(c, new Intent(c, DriveActivity.class).setAction(DriveActivity.ASK));
    }

    private void stop() {
        if (!driving) return;
        driving = false;
        armed = false;   // not straight back on while it's still sideways
        main.removeCallbacks(tick);
        hideMenu();
        if (bar != null) try { wm.removeView(bar); } catch (RuntimeException ignored) {}
        bar = null;
        talkKey = playKey = nextKey = null;
        listen();
    }

    /** The side rail, docked flush to the edge (into the camera cutout too, so no strip shows beside it), as short as its
     *  keys and centred: Menu, Talk, pause and next while the phone plays, Full map. Or, with the map full screen (mini),
     *  just Menu and "‹›" to bring the rest back. All keys alike; the new rail goes up before the old one comes down, so
     *  there's always a window asking for landscape. */
    private void showBar() {
        View old = bar;
        boolean right = onRight(c);
        talkKey = playKey = nextKey = null;
        LinearLayout col = Ui.vbox(c);
        col.setGravity(Gravity.CENTER_HORIZONTAL);
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(NIGHT);
        float r = Ui.dp(c, 22);
        bg.setCornerRadii(right ? new float[]{r, r, 0, 0, 0, 0, r, r} : new float[]{0, 0, r, r, r, r, 0, 0});   // round on the map's side only
        col.setBackground(bg);
        int pad = Ui.dp(c, 6);
        col.setPadding(pad, pad, pad, pad);
        col.addView(key("☰", "Menu", true, v -> showMenu()));
        if (mini) col.addView(key("‹›", "Bar", false, v -> { mini = false; showBar(); }));
        else {
            talkKey = key("🐻", "Talk", false, v -> talk());
            col.addView(talkKey);
            playKey = key("⏯️", "Pause", false, v -> { PlayerService.toggle(c); main.postDelayed(tick, 300); });
            col.addView(playKey);
            nextKey = key("⏭️", "Next", false, v -> PlayerService.next(c));
            col.addView(nextKey);
            col.addView(key("🗺️", "Full map", false, v -> fullMap()));
        }
        col.setOnApplyWindowInsetsListener((v, in) -> {   // the cutout's width goes to padding on the edge side
            android.graphics.Insets cut = in.getInsets(WindowInsets.Type.displayCutout());
            v.setPadding(pad + (right ? 0 : cut.left), pad, pad + (right ? cut.right : 0), pad);
            return in;
        });
        WindowManager.LayoutParams lp = new WindowManager.LayoutParams(WindowManager.LayoutParams.WRAP_CONTENT, WindowManager.LayoutParams.WRAP_CONTENT,
                WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY, WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
                | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN, PixelFormat.TRANSLUCENT);
        lp.gravity = (right ? Gravity.END : Gravity.START) | Gravity.CENTER_VERTICAL;
        lp.layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS;
        lp.setFitInsetsTypes(WindowInsets.Type.navigationBars());   // (never over the back / home buttons)
        lp.screenOrientation = ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE;   // sideways (either way up) until End
        try { wm.addView(col, lp); } catch (RuntimeException e) {
            if (old == null) driving = false;
            return;
        }
        bar = col;
        if (old != null) try { wm.removeView(old); } catch (RuntimeException ignored) {}
        refresh();
    }

    /** The map on the whole screen: the rail shrinks to its Menu key. */
    private void fullMap() {
        hideMenu();
        openApp(MAPS, "Google Maps");
        if (!mini) { mini = true; showBar(); }
    }

    /** Every second while driving: the play keys, the call and the clock follow what's going on. */
    private void refresh() {
        if (!driving || bar == null) return;
        JSONObject song = PlayerService.active() ? PlayerService.current() : null;
        boolean playing = PlayerService.playing || PlayerService.preparing;
        if (playKey != null) {
            playKey.setVisibility(song != null ? View.VISIBLE : View.GONE);
            nextKey.setVisibility(song != null ? View.VISIBLE : View.GONE);
            setKey(playKey, playing ? "⏸️" : "▶️", playing ? "Pause" : "Play", false);
        }
        boolean call = FloatCall.active();
        if (talkKey != null) setKey(talkKey, "🐻", call ? "End call" : "Talk", call);
        if (menu != null) {
            clock.setText(new java.text.SimpleDateFormat("HH:mm", Locale.ROOT).format(new java.util.Date()));   // (the phone's own time zone)
            nowRow.setVisibility(song != null ? View.VISIBLE : View.GONE);
            if (song != null) {
                String artist = song.optString("artist");
                nowSong.setText(song.optString("title") + (artist.isEmpty() ? "" : "  ·  " + artist));
                setKey(nowPlay, playing ? "⏸️" : "▶️", null, true);
            }
        }
        main.removeCallbacks(tick);
        main.postDelayed(tick, 1000);
    }

    /** A call with Karu (CallActivity starts it from a visible screen, for the microphone; again hangs up). */
    private void talk() {
        hideMenu();
        ControlService.launch(c, new Intent(c, CallActivity.class));
        main.postDelayed(tick, 800);
    }

    private void openApp(String pkg, String name) {
        Intent i = c.getPackageManager().getLaunchIntentForPackage(pkg);
        if (i == null) Toast.makeText(c, name + " isn't installed", Toast.LENGTH_LONG).show();
        else ControlService.launch(c, i);
    }

    private boolean installed(String pkg) { return c.getPackageManager().getLaunchIntentForPackage(pkg) != null; }

    // ---------------- the menu: the whole screen, big tiles, like a car's ----------------

    private void showMenu() {
        if (menu != null || wm == null) return;
        LinearLayout box = Ui.vbox(c);
        box.setBackgroundColor(0xFA11161D);
        int side = Ui.dp(c, 18);
        box.setPadding(side, Ui.dp(c, 12), side, Ui.dp(c, 14));
        box.setOnApplyWindowInsetsListener((v, in) -> {   // dark right to the edges, the tiles clear of the cutout
            android.graphics.Insets cut = in.getInsets(WindowInsets.Type.displayCutout() | WindowInsets.Type.statusBars());
            v.setPadding(side + cut.left, Ui.dp(c, 12) + cut.top, side + cut.right, Ui.dp(c, 14));
            return in;
        });

        LinearLayout head = Ui.hbox(c);
        head.setGravity(Gravity.CENTER_VERTICAL);
        clock = Ui.text(c, "", 34, LIGHT);
        clock.setTypeface(Ui.BOLD);
        head.addView(clock, new LinearLayout.LayoutParams(-2, -2));
        TextView name = Ui.text(c, "   Drive", 20, 0xFF9AA0A6);
        head.addView(name, new LinearLayout.LayoutParams(0, -2, 1));
        TextView close = flat("‹  Back", LIGHT, false, v -> hideMenu());
        head.addView(close, new LinearLayout.LayoutParams(Ui.dp(c, 150), Ui.dp(c, 60)));
        box.addView(head);

        List<Object[]> tiles = new ArrayList<>();   // {icon, label, kind (0: plain, 1: gold accent, 2: red), click}
        tiles.add(new Object[]{"📍", "Map", 1, (Runnable) () -> { hideMenu(); openApp(MAPS, "Google Maps"); main.postDelayed(this::askWhere, 700); }});
        tiles.add(new Object[]{"🎵", "Music", 1, (Runnable) () -> {
            hideMenu();
            ControlService.launch(c, new Intent(c, DriveActivity.class).setAction(DriveActivity.MUSIC));
        }});
        if (installed(YOUTUBE)) tiles.add(new Object[]{"📺", "YouTube", 0, (Runnable) () -> { hideMenu(); openApp(YOUTUBE, "YouTube"); }});
        tiles.add(new Object[]{"🐻", "Talk to Karu", 0, (Runnable) this::talk});
        tiles.add(new Object[]{"📞", "Phone", 0, (Runnable) () -> {
            hideMenu();
            ControlService.launch(c, new Intent(Intent.ACTION_DIAL));
        }});
        if (installed(WHATSAPP)) tiles.add(new Object[]{"💬", "WhatsApp", 0, (Runnable) () -> { hideMenu(); openApp(WHATSAPP, "WhatsApp"); }});
        tiles.add(new Object[]{"🗺️", "Full map", 0, (Runnable) this::fullMap});
        tiles.add(new Object[]{"↔️", onRight(c) ? "Bar to the left" : "Bar to the right", 0, (Runnable) () -> {
            Karu.prefs(c).edit().putBoolean("drive_right", !onRight(c)).apply();
            hideMenu();
            showBar();
        }});
        tiles.add(new Object[]{"⏹️", "End drive", 2, (Runnable) this::stop});

        int cols = tiles.size() > 8 ? 5 : 4, rows = (tiles.size() + cols - 1) / cols;
        LinearLayout grid = Ui.vbox(c);
        grid.setPadding(0, Ui.dp(c, 10), 0, 0);
        for (int r = 0; r < rows; r++) {
            LinearLayout row = Ui.hbox(c);
            for (int k = 0; k < cols; k++) {
                int i = r * cols + k;
                View cell;
                if (i < tiles.size()) {
                    Object[] t = tiles.get(i);
                    Runnable run = (Runnable) t[3];
                    cell = tile((String) t[0], (String) t[1], (int) t[2], v -> run.run());
                } else cell = new View(c);
                LinearLayout.LayoutParams l = new LinearLayout.LayoutParams(0, -1, 1);
                l.setMargins(Ui.dp(c, 6), Ui.dp(c, 6), Ui.dp(c, 6), Ui.dp(c, 6));
                row.addView(cell, l);
            }
            grid.addView(row, new LinearLayout.LayoutParams(-1, 0, 1));   // (the grid's height is fixed: rows share it)
        }
        box.addView(grid, new LinearLayout.LayoutParams(-1, 0, 1));

        nowRow = Ui.hbox(c);   // while the phone plays: what, and big back / pause / next
        nowRow.setGravity(Gravity.CENTER_VERTICAL);
        nowRow.setPadding(Ui.dp(c, 6), Ui.dp(c, 6), Ui.dp(c, 6), 0);
        TextView note = Ui.text(c, "🎵", 22, LIGHT);
        nowRow.addView(note, new LinearLayout.LayoutParams(-2, -2));
        nowSong = Ui.text(c, "", 20, LIGHT);
        nowSong.setTypeface(Ui.MEDIUM);
        nowSong.setSingleLine(true);
        nowSong.setEllipsize(android.text.TextUtils.TruncateAt.END);
        nowSong.setPadding(Ui.dp(c, 10), 0, Ui.dp(c, 10), 0);
        nowRow.addView(nowSong, new LinearLayout.LayoutParams(0, -2, 1));
        nowRow.addView(flat("⏮️", LIGHT, false, v -> PlayerService.prev(c)), now());
        nowPlay = flat("⏯️", LIGHT, true, v -> { PlayerService.toggle(c); main.postDelayed(tick, 300); });
        nowRow.addView(nowPlay, now());
        nowRow.addView(flat("⏭️", LIGHT, false, v -> PlayerService.next(c)), now());
        box.addView(nowRow, new LinearLayout.LayoutParams(-1, -2));

        WindowManager.LayoutParams lp = new WindowManager.LayoutParams(WindowManager.LayoutParams.MATCH_PARENT, WindowManager.LayoutParams.MATCH_PARENT,
                WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY, WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
                | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN, PixelFormat.OPAQUE);
        lp.layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS;
        lp.setFitInsetsTypes(WindowInsets.Type.navigationBars());
        lp.screenOrientation = ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE;
        try { wm.addView(box, lp); } catch (RuntimeException e) { return; }
        menu = box;
        refresh();
    }

    private LinearLayout.LayoutParams now() {
        LinearLayout.LayoutParams l = new LinearLayout.LayoutParams(Ui.dp(c, 104), Ui.dp(c, 64));
        l.setMarginStart(Ui.dp(c, 8));
        return l;
    }

    private void hideMenu() {
        if (menu != null) try { wm.removeView(menu); } catch (RuntimeException ignored) {}
        menu = null;
        clock = nowSong = nowPlay = null;
        nowRow = null;
    }

    // ---------------- the look: one family, big and plain, to see at a glance ----------------

    /** The plain dark key everything is made of: a faint fill and edge, or (accent) a gold edge. */
    static GradientDrawable keyShape(Context c, int edge, int radiusDp) {
        GradientDrawable d = Ui.round(c, KEY, radiusDp);
        d.setStroke(Ui.dp(c, edge == KEY_EDGE ? 1 : 2), edge);
        return d;
    }

    /** A rail key: the icon over a small label, all the same size (62 x 62 dp, a glove's worth). */
    private TextView key(String icon, String label, boolean accent, View.OnClickListener click) {
        TextView t = Ui.text(c, "", 12, LIGHT);
        t.setTypeface(Ui.MEDIUM);
        t.setGravity(Gravity.CENTER);
        t.setIncludeFontPadding(false);
        t.setOnClickListener(click);
        setKey(t, icon, label, accent);
        LinearLayout.LayoutParams l = new LinearLayout.LayoutParams(Ui.dp(c, 62), Ui.dp(c, 62));
        l.setMargins(0, Ui.dp(c, 2), 0, Ui.dp(c, 2));
        t.setLayoutParams(l);
        return t;
    }

    /** A key's icon and label (label null: the icon alone, bigger); accent: gold icon tint and edge. */
    private void setKey(TextView t, String icon, String label, boolean accent) {
        android.text.SpannableStringBuilder s = new android.text.SpannableStringBuilder(icon);
        s.setSpan(new android.text.style.RelativeSizeSpan(label == null ? 2.4f : 2f), 0, icon.length(), 0);
        if (accent) s.setSpan(new android.text.style.ForegroundColorSpan(GOLD), 0, icon.length(), 0);
        if (label != null) s.append("\n").append(label);
        t.setText(s);
        t.setBackground(Ui.touch(c, keyShape(c, accent ? GOLD : KEY_EDGE, 16), 16));
    }

    /** A menu tile: a big icon over a big word; gold edge and word for the main ones, red for End. */
    private TextView tile(String icon, String label, int kind, View.OnClickListener click) {
        int colour = kind == 1 ? GOLD : kind == 2 ? END_RED : LIGHT;
        android.text.SpannableStringBuilder s = new android.text.SpannableStringBuilder(icon);
        s.setSpan(new android.text.style.RelativeSizeSpan(1.8f), 0, icon.length(), 0);
        if (kind == 2) s.setSpan(new android.text.style.ForegroundColorSpan(END_RED), 0, icon.length(), 0);
        s.append("\n").append(label);
        TextView t = Ui.text(c, "", 23, colour);
        t.setText(s);
        t.setTypeface(Ui.BOLD);
        t.setGravity(Gravity.CENTER);
        t.setMaxLines(3);
        t.setBackground(Ui.touch(c, keyShape(c, kind == 1 ? GOLD : kind == 2 ? 0x99FF7A8A : KEY_EDGE, 22), 22));
        t.setOnClickListener(click);
        return t;
    }

    /** A flat key with text (Back, the music controls); accent: the gold edge. */
    private TextView flat(String text, int colour, boolean accent, View.OnClickListener click) {
        TextView t = Ui.text(c, text, 22, colour);
        t.setTypeface(Ui.BOLD);
        t.setGravity(Gravity.CENTER);
        t.setBackground(Ui.touch(c, keyShape(c, accent ? GOLD : KEY_EDGE, 18), 18));
        t.setOnClickListener(click);
        return t;
    }

    private TextView pill(String label, boolean primary, View.OnClickListener click) {
        TextView t = Ui.text(c, label, 16, primary ? Ui.BG : Ui.TEXT);
        t.setTypeface(Ui.MEDIUM);
        t.setGravity(Gravity.CENTER);
        t.setPadding(Ui.dp(c, 18), Ui.dp(c, 10), Ui.dp(c, 18), Ui.dp(c, 10));
        t.setBackground(Ui.touch(c, primary ? Ui.gold(c, 20) : Ui.round(c, 0x33FFFFFF, 20), 20));
        t.setOnClickListener(click);
        LinearLayout.LayoutParams l = new LinearLayout.LayoutParams(-2, -2);
        l.setMarginStart(Ui.dp(c, 8));
        t.setLayoutParams(l);
        return t;
    }
}
