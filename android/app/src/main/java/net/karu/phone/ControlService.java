package net.karu.phone;

import android.accessibilityservice.AccessibilityService;
import android.accessibilityservice.GestureDescription;
import android.app.KeyguardManager;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Path;
import android.graphics.PixelFormat;
import android.graphics.Rect;
import android.graphics.drawable.GradientDrawable;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.view.accessibility.AccessibilityEvent;
import android.view.accessibility.AccessibilityNodeInfo;
import android.widget.LinearLayout;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.regex.Pattern;

/**
 * Voice control of the phone: while a run the owner asked for is going, reads what's on the screen, asks the server for the
 * next step (taskd/control.py) and does it, with a panel on top saying what's happening, and a Stop button (on a
 * floating call, Karu's card in the corner instead, and he says it on the call); what it taps is outlined first. Between
 * runs it reads nothing. It also draws the floating call's Karu (windows()), and starts screens for it (launch()). Off limits, checked here so those screens never leave the phone: BLOCKED apps, the lock
 * screen, and any screen with a password field.
 */
public class ControlService extends AccessibilityService {
    private static final int MAX_NODES = 70, MAX_VISITED = 2500, MAX_TURNS = 40;
    private static final long ANSWER_MS = 110_000;
    static final Pattern BLOCKED = Pattern.compile("bank|\\bpay\\b|payment|paypal|wallet|ledger|crypto|blockchain|binance|coinbase|revolut|wise\\b|"
            + "trade\\W?republic|invest|insurance|authenticator|\\.auth\\b|password|credentialmanager|bitwarden|lastpass|onepassword|1password|keepass|"
            + "termux|tailscale|health|moncompte|"
            + "^com\\.android\\.settings|^com\\.android\\.systemui|packageinstaller|permissioncontroller|^com\\.google\\.android\\.gms|^com\\.android\\.stk", Pattern.CASE_INSENSITIVE);

    private static volatile ControlService self;
    private final Handler main = new Handler(Looper.getMainLooper());
    private volatile Thread run;
    private volatile boolean cancelled;
    private volatile Boolean answered;
    private volatile Speaker voice;
    private final List<AccessibilityNodeInfo> shown = new ArrayList<>();
    private View panel;
    private TextView panelText;
    private LinearLayout panelAsk;

    /** Switched on in Android's accessibility settings? (Connected or not: the system may be starting it.) */
    static boolean allowed(Context c) {
        String on = Settings.Secure.getString(c.getContentResolver(), Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES);
        return on != null && on.contains(c.getPackageName() + "/");
    }

    /** False if it isn't running (not switched on). */
    static boolean start(String session) {
        ControlService s = self;
        if (s == null) return false;
        s.begin(session);
        return true;
    }

    /** A run is going: "stop" and "yes" are about it. */
    static boolean busy() {
        ControlService s = self;
        Thread t = s == null ? null : s.run;
        return t != null && t.isAlive();
    }

    /** The owner's yes or no, from the panel or by voice. */
    static void answer(boolean yes) {
        ControlService s = self;
        if (s != null) s.answered = yes;
    }

    static void cancel() {
        ControlService s = self;
        if (s != null) s.stopRun();
    }

    /** The microphone is about to listen: Karu mustn't talk over it, or be heard by it. */
    static void hush() {
        ControlService s = self;
        Speaker v = s == null ? null : s.voice;
        if (v != null) v.stop();
    }

    /** Where to draw over every app (an accessibility overlay: no other permission needed); null if it isn't on. */
    static WindowManager windows() {
        ControlService s = self;
        return s == null ? null : s.getSystemService(WindowManager.class);
    }

    /** The app on the screen now ("" if unknown or voice control is off). */
    static String front() {
        ControlService s = self;
        if (s == null) return "";
        try {
            AccessibilityNodeInfo root = s.getRootInActiveWindow();
            return root == null || root.getPackageName() == null ? "" : root.getPackageName().toString();
        } catch (RuntimeException e) { return ""; }
    }

    /** A context that may start screens while Karu isn't on the screen (a bound accessibility service may). */
    static Context launcher(Context fallback) {
        ControlService s = self;
        return s != null ? s : fallback;
    }

    static void launch(Context fallback, Intent i) {
        try { launcher(fallback).startActivity(i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)); } catch (RuntimeException ignored) {}
    }

    @Override
    protected void onServiceConnected() { self = this; DriveMode.watch(this); }

    @Override
    public void onAccessibilityEvent(AccessibilityEvent e) {}   // nothing is watched: only what a run reads

    @Override
    public void onInterrupt() {}

    @Override
    public void onDestroy() {
        self = null;
        DriveMode.unwatch();
        stopRun();
        main.post(this::hidePanel);
        super.onDestroy();
    }

    private void begin(String session) {
        stopRun();
        cancelled = false;
        answered = null;
        Thread t = new Thread(() -> loop(session), "karu-control");
        run = t;
        t.start();
    }

    private void stopRun() {
        cancelled = true;
        hush();
        Thread t = run;
        if (t != null) t.interrupt();
    }

    // ---------------- the run ----------------

    private void loop(String session) {
        voice = new Speaker(this);
        if (FloatCall.active()) FloatCall.control("Using your phone", false);
        else main.post(() -> showPanel("Karu is using your phone"));
        Boolean confirmed = null;
        try {
            Thread.sleep(500);   // Karu's own screen on its way out
            for (int turn = 0; turn < MAX_TURNS && !cancelled; turn++) {
                FloatCall.busy();
                JSONObject body = new JSONObject().put("session", session);
                if (confirmed != null) { body.put("confirmed", confirmed.booleanValue()); confirmed = null; }
                if (getSystemService(KeyguardManager.class).isKeyguardLocked()) body.put("problem", "Your phone is locked, so I stopped.");
                else body.put("screen", read());
                JSONObject r = Karu.parse(Karu.request(this, "POST", "/phone/control/step", "application/json",
                        body.toString().getBytes(StandardCharsets.UTF_8), 120000));
                if (cancelled) break;
                String what = r.optString("do");
                switch (what) {
                    case "done":
                        String say = r.optString("say");
                        status(say.isEmpty() ? "Done" : say);
                        if (!say.isEmpty()) speak(say);
                        return;
                    case "confirm":
                        status(r.optString("say"));
                        main.post(() -> { if (panelAsk != null) panelAsk.setVisibility(View.VISIBLE); });
                        if (FloatCall.active()) FloatCall.control(r.optString("say"), true);
                        answered = null;
                        speak(r.optString("say"));
                        long until = System.currentTimeMillis() + ANSWER_MS;
                        while (answered == null && !cancelled && System.currentTimeMillis() < until) Thread.sleep(200);
                        main.post(() -> { if (panelAsk != null) panelAsk.setVisibility(View.GONE); });
                        if (FloatCall.active()) FloatCall.control("Using your phone", false);
                        confirmed = answered;
                        Thread.sleep(600);   // Karu's screen, if the answer was said there, on its way out
                        break;
                    case "lock":
                        performGlobalAction(GLOBAL_ACTION_LOCK_SCREEN);
                        return;
                    default:
                        act(what, r);
                }
            }
        } catch (InterruptedException e) {
            // stopped
        } catch (Exception e) {
            if (!cancelled) speak("I lost touch with the server, so I stopped.");
        } finally {
            if (cancelled) sayStopped(session);
            shown.clear();
            voice = null;
            FloatCall.control(null, false);
            main.postDelayed(this::hidePanel, 300);
        }
    }

    private void sayStopped(String session) {
        new Thread(() -> {
            try {
                Karu.request(this, "POST", "/phone/control/step", "application/json",
                        new JSONObject().put("session", session).put("problem", "Stopped.").toString().getBytes(StandardCharsets.UTF_8), 15000);
            } catch (Exception ignored) {
            }
        }).start();
    }

    private void speak(String s) {
        if (FloatCall.active()) { if (!s.isEmpty()) FloatCall.say(s); return; }   // on the call, in his voice
        Speaker v = voice;
        if (v != null && !s.isEmpty() && Karu.prefs(this).getBoolean("speak", true)) v.say(s);
    }

    private void status(String s) {
        if (FloatCall.active()) FloatCall.control(s, false);
        main.post(() -> { if (panelText != null) panelText.setText(s); });
    }

    private void act(String what, JSONObject r) throws InterruptedException {
        long settle = 1200;
        switch (what) {
            case "tap": {
                status("Tapping " + r.optString("label"));
                AccessibilityNodeInfo n = node(r);
                if (n != null) { outline(n); tap(n); }
                break;
            }
            case "type": {
                status("Typing " + r.optString("text"));
                AccessibilityNodeInfo n = node(r);
                if (n != null) {
                    outline(n);
                    n.performAction(AccessibilityNodeInfo.ACTION_FOCUS);
                    Bundle b = new Bundle();
                    b.putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, r.optString("text"));
                    n.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, b);
                }
                settle = 700;
                break;
            }
            case "scroll":
                status("Scrolling");
                scroll("up".equals(r.optString("dir")));
                settle = 900;
                break;
            case "open":
                status("Opening " + r.optString("label"));
                Intent i = getPackageManager().getLaunchIntentForPackage(r.optString("pkg"));
                if (i != null) startActivity(i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
                settle = 2000;
                break;
            case "back": performGlobalAction(GLOBAL_ACTION_BACK); break;
            case "home": performGlobalAction(GLOBAL_ACTION_HOME); break;
            case "notifications": performGlobalAction(GLOBAL_ACTION_NOTIFICATIONS); break;
            case "recents": performGlobalAction(GLOBAL_ACTION_RECENTS); break;
            case "screenshot":
                main.post(this::hidePanel);   // not in the picture
                Thread.sleep(300);
                performGlobalAction(GLOBAL_ACTION_TAKE_SCREENSHOT);
                break;
            default:   // "wait"
        }
        Thread.sleep(settle);
    }

    private AccessibilityNodeInfo node(JSONObject r) {
        int i = r.optInt("node", -1);
        return i >= 0 && i < shown.size() ? shown.get(i) : null;
    }

    private void tap(AccessibilityNodeInfo n) {
        for (AccessibilityNodeInfo p = n; p != null; p = p.getParent()) {
            if (p.isClickable() && p.performAction(AccessibilityNodeInfo.ACTION_CLICK)) return;
        }
        Rect b = new Rect();
        n.getBoundsInScreen(b);
        Path path = new Path();
        path.moveTo(b.exactCenterX(), b.exactCenterY());
        gesture(new GestureDescription.Builder().addStroke(new GestureDescription.StrokeDescription(path, 0, 60)).build());
    }

    /** A touch of its own: through the floating Karu, if he's where it lands. */
    private void gesture(GestureDescription g) {
        FloatCall.passThrough(true);
        main.postDelayed(() -> dispatchGesture(g, new GestureResultCallback() {
            @Override public void onCompleted(GestureDescription d) { FloatCall.passThrough(false); }
            @Override public void onCancelled(GestureDescription d) { FloatCall.passThrough(false); }
        }, null), 80);
    }

    /** A gold frame around what it's about to tap or type into, so you see it before it happens. */
    private void outline(AccessibilityNodeInfo n) throws InterruptedException {
        Rect b = new Rect();
        n.getBoundsInScreen(b);
        if (b.isEmpty()) return;
        int pad = Ui.dp(this, 3);
        main.post(() -> {
            View frame = new View(this);
            GradientDrawable d = Ui.round(this, 0x22FFD54A, 10);
            d.setStroke(Ui.dp(this, 3), 0xFFFFD54A);
            frame.setBackground(d);
            WindowManager.LayoutParams lp = new WindowManager.LayoutParams(b.width() + 2 * pad, b.height() + 2 * pad,
                    WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY, WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
                    | WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN
                    | WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS, PixelFormat.TRANSLUCENT);
            lp.gravity = Gravity.TOP | Gravity.START;
            lp.x = b.left - pad;
            lp.y = b.top - pad;
            WindowManager wm = getSystemService(WindowManager.class);
            try { wm.addView(frame, lp); } catch (RuntimeException e) { return; }
            main.postDelayed(() -> { try { wm.removeView(frame); } catch (RuntimeException ignored) {} }, 1100);
        });
        Thread.sleep(450);   // seen, then done
    }

    private void scroll(boolean up) {
        AccessibilityNodeInfo root = getRootInActiveWindow();
        AccessibilityNodeInfo list = root == null ? null : findScrollable(root, 0);
        int action = up ? AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD : AccessibilityNodeInfo.ACTION_SCROLL_FORWARD;
        if (list != null && list.performAction(action)) return;
        android.util.DisplayMetrics m = getResources().getDisplayMetrics();
        Path path = new Path();
        path.moveTo(m.widthPixels / 2f, m.heightPixels * (up ? 0.3f : 0.7f));
        path.lineTo(m.widthPixels / 2f, m.heightPixels * (up ? 0.7f : 0.3f));
        gesture(new GestureDescription.Builder().addStroke(new GestureDescription.StrokeDescription(path, 0, 300)).build());
    }

    private AccessibilityNodeInfo findScrollable(AccessibilityNodeInfo n, int depth) {
        if (n.isScrollable() && n.isVisibleToUser()) return n;
        for (int i = 0; i < n.getChildCount() && depth < 30; i++) {
            AccessibilityNodeInfo c = n.getChild(i);
            AccessibilityNodeInfo hit = c == null ? null : findScrollable(c, depth + 1);
            if (hit != null) return hit;
        }
        return null;
    }

    // ---------------- reading the screen ----------------

    private String appLabel(String pkg) {
        PackageManager pm = getPackageManager();
        try {
            return pm.getApplicationLabel(pm.getApplicationInfo(pkg, 0)).toString();
        } catch (PackageManager.NameNotFoundException e) {
            return pkg;
        }
    }

    static boolean blocked(String pkg, String label) {
        return BLOCKED.matcher(pkg).find() || BLOCKED.matcher(label).find();
    }

    /** {pkg, app, nodes: [{i, k: edit|button|check|text, l, id, c}]}, or {pkg, app, blocked: true} and nothing else. */
    private JSONObject read() throws JSONException, InterruptedException {
        shown.clear();
        AccessibilityNodeInfo root = null;
        for (int i = 0; i < 12; i++) {   // while an app is opening, or Karu's own screen is leaving
            root = getRootInActiveWindow();
            if (root != null && root.getPackageName() != null && !getPackageName().contentEquals(root.getPackageName())) break;
            root = null;
            Thread.sleep(250);
        }
        JSONObject screen = new JSONObject();
        JSONArray nodes = new JSONArray();
        screen.put("nodes", nodes);
        if (root == null) return screen.put("pkg", "").put("app", "");
        String pkg = root.getPackageName().toString(), label = appLabel(pkg);
        screen.put("pkg", pkg).put("app", label);
        if (blocked(pkg, label)) return screen.put("blocked", true);
        int[] visited = {0};
        if (hasPassword(root, visited, 0)) return screen.put("blocked", true).put("password", true);
        visited[0] = 0;
        visit(root, nodes, visited, 0);
        return screen;
    }

    private boolean hasPassword(AccessibilityNodeInfo n, int[] visited, int depth) {
        if (n.isPassword()) return true;
        if (visited[0]++ > MAX_VISITED || depth > 60) return false;
        for (int i = 0; i < n.getChildCount(); i++) {
            AccessibilityNodeInfo c = n.getChild(i);
            if (c != null && hasPassword(c, visited, depth + 1)) return true;
        }
        return false;
    }

    private void visit(AccessibilityNodeInfo n, JSONArray out, int[] visited, int depth) throws JSONException {
        if (visited[0]++ > MAX_VISITED || depth > 60 || shown.size() >= MAX_NODES || !n.isVisibleToUser()) return;
        String own = own(n);
        boolean edit = n.isEditable(), click = n.isClickable() || n.isCheckable();
        if (edit) { add(n, "edit", own.isEmpty() && n.getHintText() != null ? n.getHintText().toString() : own, out); return; }
        if (click && !hasClickableInside(n)) {
            String l = own.isEmpty() ? joined(n) : own;
            add(n, n.isCheckable() ? "check" : "button", l, out);
            return;
        }
        if (!own.isEmpty()) add(n, click ? "button" : "text", own, out);
        for (int i = 0; i < n.getChildCount(); i++) {
            AccessibilityNodeInfo c = n.getChild(i);
            if (c != null) visit(c, out, visited, depth + 1);
        }
    }

    private void add(AccessibilityNodeInfo n, String kind, String label, JSONArray out) throws JSONException {
        String id = n.getViewIdResourceName();
        id = id == null ? "" : id.substring(id.lastIndexOf('/') + 1);
        if (label.isEmpty() && id.isEmpty()) return;   // nothing to know it by: not tappable by accident
        JSONObject o = new JSONObject().put("i", shown.size()).put("k", kind).put("l", label.isEmpty() ? id.replace('_', ' ') : Sync.trim(label, 120));
        if (!id.isEmpty()) o.put("id", id);
        if (n.isChecked()) o.put("c", true);
        out.put(o);
        shown.add(n);
    }

    private static String own(AccessibilityNodeInfo n) {
        CharSequence s = n.getText() != null && n.getText().length() > 0 ? n.getText() : n.getContentDescription();
        return s == null ? "" : s.toString().replaceAll("\\s+", " ").trim();
    }

    private boolean hasClickableInside(AccessibilityNodeInfo n) {
        for (int i = 0; i < n.getChildCount(); i++) {
            AccessibilityNodeInfo c = n.getChild(i);
            if (c != null && (c.isClickable() || c.isEditable() || hasClickableInside(c))) return true;
        }
        return false;
    }

    /** A row with no label of its own (a chat in a list): the words inside it. */
    private String joined(AccessibilityNodeInfo n) {
        StringBuilder b = new StringBuilder();
        collect(n, b, 0);
        return b.toString().trim();
    }

    private void collect(AccessibilityNodeInfo n, StringBuilder b, int depth) {
        for (int i = 0; i < n.getChildCount() && b.length() < 120 && depth < 12; i++) {
            AccessibilityNodeInfo c = n.getChild(i);
            if (c == null) continue;
            String own = own(c);
            if (!own.isEmpty()) b.append(b.length() > 0 ? ", " : "").append(own);
            collect(c, b, depth + 1);
        }
    }

    // ---------------- the panel on top ----------------

    private void showPanel(String text) {
        hidePanel();
        LinearLayout box = Ui.vbox(this);
        GradientDrawable bg = Ui.round(this, 0xF0141A3A, 22);
        bg.setStroke(Ui.dp(this, 1), 0x66FFD54A);
        box.setBackground(bg);
        box.setPadding(Ui.dp(this, 16), Ui.dp(this, 10), Ui.dp(this, 10), Ui.dp(this, 10));
        LinearLayout line = Ui.hbox(this);
        panelText = Ui.text(this, "🐻  " + text, 14, Ui.TEXT);
        line.addView(panelText, new LinearLayout.LayoutParams(0, -2, 1));
        line.addView(pill("Stop", false, v -> stopRun()));
        box.addView(line);
        panelAsk = Ui.hbox(this);
        panelAsk.setGravity(Gravity.END);
        panelAsk.setVisibility(View.GONE);
        panelAsk.setPadding(0, Ui.dp(this, 8), 0, 0);
        panelAsk.addView(pill("No", false, v -> answered = false));
        panelAsk.addView(pill("Yes", true, v -> answered = true));
        box.addView(panelAsk);
        WindowManager.LayoutParams lp = new WindowManager.LayoutParams(WindowManager.LayoutParams.MATCH_PARENT, WindowManager.LayoutParams.WRAP_CONTENT,
                WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY, WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE, PixelFormat.TRANSLUCENT);
        lp.gravity = Gravity.TOP;
        lp.x = 0;
        lp.y = Ui.dp(this, 36);
        lp.horizontalMargin = 0.03f;
        try {
            getSystemService(WindowManager.class).addView(box, lp);
            panel = box;
        } catch (RuntimeException ignored) {   // no panel, no Stop button: don't go on without one
            stopRun();
        }
    }

    private TextView pill(String label, boolean primary, View.OnClickListener click) {
        TextView t = Ui.text(this, label, 14, primary ? Ui.BG : Ui.TEXT);
        t.setTypeface(Ui.MEDIUM);
        t.setGravity(Gravity.CENTER);
        t.setPadding(Ui.dp(this, 16), Ui.dp(this, 8), Ui.dp(this, 16), Ui.dp(this, 8));
        t.setBackground(Ui.touch(this, primary ? Ui.gold(this, 18) : Ui.round(this, 0x33FFFFFF, 18), 18));
        t.setOnClickListener(click);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-2, -2);
        lp.setMarginStart(Ui.dp(this, 6));
        t.setLayoutParams(lp);
        return t;
    }

    private void hidePanel() {
        if (panel == null) return;
        try { getSystemService(WindowManager.class).removeView(panel); } catch (RuntimeException ignored) {}
        panel = null;
        panelText = null;
        panelAsk = null;
    }
}
