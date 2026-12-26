package net.karu.phone;

import android.Manifest;
import android.app.Activity;
import android.app.NotificationManager;
import android.app.role.RoleManager;
import android.content.ComponentName;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Insets;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Bundle;
import android.os.PowerManager;
import android.provider.Settings;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Switch;
import android.widget.TextView;

import org.json.JSONObject;

import java.io.IOException;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Iterator;
import java.util.Locale;
import java.util.TimeZone;

/** The server and token, what Karu may read on the phone, and how it behaves. */
public class SetupActivity extends Activity {
    private static final int BG = TalkActivity.BG, CARD = TalkActivity.CARD, ACCENT = TalkActivity.ACCENT,
            TEXT = TalkActivity.TEXT, DIM = TalkActivity.DIM;
    static final String[] PERMS = {Manifest.permission.RECORD_AUDIO, Manifest.permission.ACCESS_FINE_LOCATION,
            Manifest.permission.ACCESS_COARSE_LOCATION, Manifest.permission.READ_SMS, Manifest.permission.SEND_SMS,
            Manifest.permission.READ_CALL_LOG, Manifest.permission.CALL_PHONE, Manifest.permission.READ_CONTACTS,
            Manifest.permission.READ_CALENDAR, Manifest.permission.WRITE_CALENDAR, Manifest.permission.POST_NOTIFICATIONS};

    private EditText url, token;
    private TextView conn, serverState;
    private LinearLayout access;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        setContentView(build());
        Uri link = getIntent().getData();   // karu://setup?u=...&t=... from the web app
        if (link != null && link.getQueryParameter("t") != null) {
            if (link.getQueryParameter("u") != null) url.setText(link.getQueryParameter("u"));
            token.setText(link.getQueryParameter("t"));
            save();
        }
    }

    private TextView wakeStatus, localStatus;
    private final Runnable wakeTick = new Runnable() {
        @Override public void run() {
            if (wakeStatus == null) return;
            wakeStatus.setText(WakeService.statusLine());
            if (localStatus != null) localStatus.setText(LocalSpeech.status(SetupActivity.this));
            wakeStatus.postDelayed(this, 300);
        }
    };

    @Override
    protected void onPause() {
        super.onPause();
        if (wakeStatus != null) wakeStatus.removeCallbacks(wakeTick);
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (wakeStatus != null) { wakeStatus.removeCallbacks(wakeTick); wakeTick.run(); }
        refreshAccess();
        if (Karu.configured(this)) loadState();
    }

    private void save() {
        Karu.prefs(this).edit().putString("url", url.getText().toString().trim())
                .putString("token", token.getText().toString().trim()).apply();
        conn.setText("Checking…");
        new Thread(() -> {
            String r;
            try {
                Karu.getJson(this, "/phone/state");
                r = "Connected to Karu ✓";
                SyncJob.schedule(this);
                SyncJob.now(this);
                AlertService.start(this);
            } catch (IOException e) {
                r = "Can't connect: " + e.getMessage() + "\nIs Tailscale on?";
            }
            String msg = r;
            runOnUiThread(() -> { conn.setText(msg); loadState(); });
        }).start();
    }

    /** What the server has had from this phone, and when. */
    private void loadState() {
        new Thread(() -> {
            String text;
            try {
                JSONObject s = Karu.getJson(this, "/phone/state").optJSONObject("synced");
                StringBuilder b = new StringBuilder();
                SimpleDateFormat f = new SimpleDateFormat("d MMM HH:mm", Locale.UK);
                f.setTimeZone(TimeZone.getDefault());
                for (Iterator<String> it = s.keys(); it.hasNext(); ) {
                    String k = it.next();
                    JSONObject v = s.getJSONObject(k);
                    b.append(k).append(": ").append(f.format(new Date((long) (v.getDouble("at") * 1000)))).append('\n');
                }
                text = b.length() == 0 ? "Nothing synced yet." : "Last sent to Karu:\n" + b.toString().trim();
            } catch (Exception e) {
                text = "";
            }
            String t = text;
            runOnUiThread(() -> serverState.setText(t));
        }).start();
    }

    private void refreshAccess() {
        access.removeAllViews();
        boolean fine = granted(Manifest.permission.ACCESS_FINE_LOCATION);
        int n = 0;
        for (String p : PERMS) if (granted(p)) n++;
        row("Microphone, location, texts, calls, contacts, calendar", n + " of " + PERMS.length + " allowed", n == PERMS.length,
                "Allow", v -> requestPermissions(PERMS, 1));
        row("Location all the time", "So Karu knows where you are with the app closed", granted(Manifest.permission.ACCESS_BACKGROUND_LOCATION),
                fine ? "Allow" : "Location first", v -> {
                    if (fine) requestPermissions(new String[]{Manifest.permission.ACCESS_BACKGROUND_LOCATION}, 2);
                });
        NotificationManager nm = getSystemService(NotificationManager.class);
        boolean notif = nm.isNotificationListenerAccessGranted(new ComponentName(this, NotifListener.class));
        row("Notifications", "Karu sees new notifications", notif, "Open", v ->
                startActivity(new Intent(Settings.ACTION_NOTIFICATION_LISTENER_DETAIL_SETTINGS)
                        .putExtra(Settings.EXTRA_NOTIFICATION_LISTENER_COMPONENT_NAME,
                                new ComponentName(this, NotifListener.class).flattenToString())));
        // Android greys out notification access for apps installed from a browser ("Restricted setting") until
        // it's allowed by hand, and the ⋮ menu only offers that after one refused try
        if (!notif) row("Greyed out or “restricted setting”?", "Tap Open above once, then App info here: ⋮ (top right) → Allow restricted settings. Then Open again.",
                false, "App info", v -> startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:" + getPackageName()))));
        RoleManager rm = getSystemService(RoleManager.class);
        boolean control = ControlService.allowed(this);
        row("Voice control of the phone", "Karu can tap, type and scroll in other apps when you ask. Installed apps → Karu voice control → On.",
                control, "Open", v -> startActivity(new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)));
        if (!control) row("Greyed out or “restricted setting”?", "Tap Open above once, then App info here: ⋮ (top right) → Allow restricted settings. Then Open again.",
                false, "App info", v -> startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:" + getPackageName()))));
        row("Power button opens Karu", "Digital assistant app → Karu. Then Settings → System → Gestures → Press and hold power button → Digital assistant.",
                rm.isRoleHeld(RoleManager.ROLE_ASSISTANT), "Open", v ->
                        startActivity(new Intent(Settings.ACTION_MANAGE_DEFAULT_APPS_SETTINGS)));
        PowerManager pm = getSystemService(PowerManager.class);
        row("Keep syncing in the background", "Lets Android run Karu's sync even when the battery saver would stop it",
                pm.isIgnoringBatteryOptimizations(getPackageName()), "Allow", v ->
                        startActivity(new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:" + getPackageName()))));
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] perms, int[] res) {
        refreshAccess();
        if (Karu.configured(this)) SyncJob.now(this);
    }

    private boolean granted(String p) { return checkSelfPermission(p) == PackageManager.PERMISSION_GRANTED; }

    // ---------------- screen ----------------

    private View build() {
        getWindow().setStatusBarColor(android.graphics.Color.TRANSPARENT);
        getWindow().setNavigationBarColor(android.graphics.Color.TRANSPARENT);
        ScrollView sv = new ScrollView(this);
        sv.setVerticalScrollBarEnabled(false);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        sv.addView(root);
        sv.setOnApplyWindowInsetsListener((v, ins) -> {
            Insets b = ins.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.ime());
            v.setPadding(b.left + dp(16), b.top + dp(12), b.right + dp(16), b.bottom + dp(16));
            return WindowInsets.CONSUMED;
        });

        TextView title = Ui.title(this, "Settings");
        root.addView(title);

        root.addView(heading("Server"));
        url = field(Karu.url(this), "https://…", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        root.addView(url);
        token = field(Karu.prefs(this).getString("token", ""), "Access token (same as the web app)",
                InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        root.addView(token);
        Button save = button("Save and test", true);
        save.setOnClickListener(v -> save());
        root.addView(save);
        conn = text("", 14, DIM);
        root.addView(conn);

        root.addView(heading("What Karu can use"));
        access = new LinearLayout(this);
        access.setOrientation(LinearLayout.VERTICAL);
        root.addView(access);

        root.addView(heading("Behaviour"));
        root.addView(toggle("Start listening when Karu opens", "listen_on_open"));
        root.addView(toggle("Power button held: a call with Karu over the screen", "power_call"));
        root.addView(toggle("Say replies out loud", "speak"));
        root.addView(toggle("Read new WhatsApp messages out loud", "announce"));
        root.addView(toggle("Send phone data to Karu", "sync"));

        root.addView(heading("Drive mode"));
        Switch drive = toggle("Phone held sideways in Karu: drive mode", "drive_auto");
        drive.setOnCheckedChangeListener((v, on) -> { Karu.prefs(this).edit().putBoolean("drive_auto", on).apply(); DriveMode.settingChanged(); });
        root.addView(drive);
        Button driveNow = Ui.button(this, "Start drive mode", false);
        driveNow.setOnClickListener(v -> startActivity(new Intent(this, DriveActivity.class).setAction(DriveActivity.START)));
        root.addView(driveNow);

        root.addView(heading("Hey Karu"));
        Switch wake = toggle("Always listen for “Hey Karu”", "wake", false);
        wake.setOnCheckedChangeListener((v, on) -> WakeService.turn(this, on));
        root.addView(wake);
        wakeStatus = text("", 14, DIM);
        root.addView(wakeStatus);
        root.addView(toggle("Only while charging or with headphones", "wake_power_only", false));
        TextView sens = text("", 16, TEXT);
        sens.setPadding(0, dp(10), 0, dp(10));
        Runnable showSens = () -> sens.setText("Sensitivity: " + WakeService.SENSITIVITY_NAMES[Karu.prefs(this).getInt("wake_sensitivity", 1)] + "  (tap to change)");
        showSens.run();
        sens.setOnClickListener(v -> {
            Karu.prefs(this).edit().putInt("wake_sensitivity", (Karu.prefs(this).getInt("wake_sensitivity", 1) + 1) % 3).apply();
            showSens.run();
            WakeService.restart(this);
        });
        root.addView(sens);
        Switch alerts = toggle("Server alerts on this phone", "alerts");
        alerts.setOnCheckedChangeListener((v, on) -> { Karu.prefs(this).edit().putBoolean("alerts", on).apply(); AlertService.start(this); });
        root.addView(alerts);
        root.addView(heading("Speech on this phone"));
        Switch local = toggle("Understand speech on this phone", "local_speech");
        local.setOnCheckedChangeListener((v, on) -> { Karu.prefs(this).edit().putBoolean("local_speech", on).apply(); LocalSpeech.fetch(this, false); });
        root.addView(local);
        localStatus = text("", 14, DIM);
        localStatus.setPadding(0, 0, 0, dp(6));
        root.addView(localStatus);
        Button fetchNow = button("Download the model now, even on mobile data (161 MB)", false);
        fetchNow.setOnClickListener(v -> LocalSpeech.fetch(this, true));
        root.addView(fetchNow);
        Button lang = button("", false);
        Runnable showLang = () -> lang.setText("Voice language: " + ("fr".equals(Karu.prefs(this).getString("lang", "en")) ? "Français" : "English"));
        showLang.run();
        lang.setOnClickListener(v -> {
            String now = Karu.prefs(this).getString("lang", "en");
            Karu.prefs(this).edit().putString("lang", "fr".equals(now) ? "en" : "fr").apply();
            showLang.run();
        });
        root.addView(lang);

        root.addView(heading("Sync"));
        Button sync = button("Sync now", false);
        sync.setOnClickListener(v -> {
            SyncJob.now(this);
            serverState.setText("Syncing…");
            serverState.postDelayed(this::loadState, 15000);
        });
        root.addView(sync);
        serverState = text("", 14, DIM);
        root.addView(serverState);
        root.addView(text("\nPhotos: share them from Gallery or Photos → Send to Karu.\n"
                + "Quick Settings: edit the tiles and drag in “Talk to Karu”.", 14, DIM));
        android.widget.FrameLayout window = new android.widget.FrameLayout(this);   // the aurora, as on the main screen
        window.setBackgroundColor(BG);
        window.addView(new SkyView(this), new android.widget.FrameLayout.LayoutParams(-1, -1));
        window.addView(sv, new android.widget.FrameLayout.LayoutParams(-1, -1));
        return window;
    }

    private void row(String name, String detail, boolean ok, String action, View.OnClickListener click) {
        LinearLayout r = new LinearLayout(this);
        r.setGravity(Gravity.CENTER_VERTICAL);
        r.setPadding(dp(14), dp(10), dp(8), dp(10));
        r.setBackground(Ui.glass(this, 20));
        LinearLayout words = new LinearLayout(this);
        words.setOrientation(LinearLayout.VERTICAL);
        words.addView(text((ok ? "✓ " : "○ ") + name, 16, ok ? TEXT : ACCENT));
        words.addView(text(detail, 13, DIM));
        r.addView(words, new LinearLayout.LayoutParams(0, -2, 1));
        if (!ok) {
            Button b = button(action, true);
            b.setOnClickListener(click);
            r.addView(b);
        }
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
        lp.setMargins(0, dp(4), 0, dp(4));
        access.addView(r, lp);
    }

    private Switch toggle(String label, String key) { return toggle(label, key, true); }

    private Switch toggle(String label, String key, boolean byDefault) {
        Switch s = new Switch(this);
        s.setText(label);
        s.setTextColor(TEXT);
        s.setTextSize(16);
        s.setPadding(0, dp(10), 0, dp(10));
        s.setChecked(Karu.prefs(this).getBoolean(key, byDefault));
        s.setOnCheckedChangeListener((v, on) -> Karu.prefs(this).edit().putBoolean(key, on).apply());
        return s;
    }

    private TextView heading(String s) {
        TextView t = text(s, 13, DIM);
        t.setAllCaps(true);
        t.setPadding(0, dp(20), 0, dp(6));
        return t;
    }

    private EditText field(String value, String hint, int type) {
        EditText e = new EditText(this);
        e.setText(value);
        e.setHint(hint);
        e.setHintTextColor(DIM);
        e.setTextColor(TEXT);
        e.setSingleLine(true);
        e.setInputType(type);
        e.setBackground(Ui.glass(this, 20));
        e.setPadding(dp(14), dp(12), dp(14), dp(12));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
        lp.setMargins(0, dp(4), 0, dp(4));
        e.setLayoutParams(lp);
        return e;
    }

    private int dp(float v) { return Math.round(v * getResources().getDisplayMetrics().density); }

    private GradientDrawable round(int color, int radiusDp) {
        GradientDrawable d = new GradientDrawable();
        d.setColor(color);
        d.setCornerRadius(dp(radiusDp));
        return d;
    }

    private TextView text(String s, float sp, int color) {
        TextView t = new TextView(this);
        t.setText(s);
        t.setTextSize(sp);
        t.setTextColor(color);
        return t;
    }

    private Button button(String label, boolean primary) {
        Button b = new Button(this);
        b.setText(label);
        b.setAllCaps(false);
        b.setTextColor(primary ? BG : TEXT);
        b.setBackground(Ui.touch(this, primary ? Ui.gold(this, 22) : Ui.glass(this, 22), 22));
        b.setStateListAnimator(null);
        b.setPadding(dp(16), 0, dp(16), 0);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-2, dp(44));
        lp.setMargins(0, dp(6), 0, dp(6));
        b.setLayoutParams(lp);
        return b;
    }
}
