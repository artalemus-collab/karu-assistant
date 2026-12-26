package net.karu.phone;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.KeyguardManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.pm.ServiceInfo;
import android.graphics.PixelFormat;
import android.graphics.drawable.GradientDrawable;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.view.Gravity;
import android.view.HapticFeedbackConstants;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewConfiguration;
import android.view.WindowManager;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;

/**
 * A call with Karu over whatever app is on the screen (the power button, CallActivity): the call (CallSession) runs in
 * this foreground service, and Karu is a small bear in a corner, drawn through ControlService's overlay, with a card
 * beside him for what you said, what he says and what he's doing on the phone. Voice control runs during the call
 * and shows its steps there (Stop, Yes/No). Tap him: he stops talking, or the card opens (End call); hold: hang up;
 * drag: move him to the other side.
 */
public class FloatCall extends Service {
    private static final String CH = "call", END = "net.karu.phone.CALL_END";
    private static final int NOTE = 41;
    private static final long CARD_MS = 6000;

    private static volatile FloatCall self;
    private final Handler main = new Handler(Looper.getMainLooper());
    private CallSession call;
    private WindowManager wm;
    private WindowManager.LayoutParams lp;
    private LinearLayout root, card, pills;
    private TextView line;
    private KaruStage bear;
    private String said = "", control;   // control: voice control's step, while a run goes
    private boolean speaking, asking, open, right = true;
    private final Runnable fold = () -> { if (control == null && !asking && !open) card.setVisibility(View.GONE); };

    /** Can a call float over the screen now: unlocked, voice control on (it draws Karu), the microphone allowed. */
    static boolean possible(Context c) {
        return ControlService.windows() != null && !c.getSystemService(KeyguardManager.class).isKeyguardLocked()
                && c.checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED;
    }

    static boolean active() { return self != null; }

    /** From a visible screen (CallActivity), so Android lets the microphone run after it leaves. */
    static void start(Context c) { c.startForegroundService(new Intent(c, FloatCall.class)); }

    static void end(Context c) {
        if (self != null) c.startService(new Intent(c, FloatCall.class).setAction(END));
    }

    /** Voice control's words: said on the call, in his voice. */
    static void say(String s) {
        FloatCall f = self;
        if (f != null && f.call != null) f.call.say(s);
    }

    /** Voice control is working: keeps the call from hanging up as quiet. */
    static void busy() {
        FloatCall f = self;
        if (f != null && f.call != null) f.call.busy();
    }

    /** What voice control is doing ("Tapping Send"); null when the run is over. asking: Yes/No wanted. */
    static void control(String step, boolean asking) {
        FloatCall f = self;
        if (f != null) f.main.post(() -> f.showControl(step, asking));
    }

    /** Touches go through Karu for a moment: voice control is tapping where he might be. */
    static void passThrough(boolean on) {
        FloatCall f = self;
        if (f != null) f.main.post(() -> {
            if (f.lp == null || f.root == null) return;
            if (on) f.lp.flags |= WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE;
            else f.lp.flags &= ~WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE;
            try { f.wm.updateViewLayout(f.root, f.lp); } catch (RuntimeException ignored) {}
        });
    }

    @Override
    public IBinder onBind(Intent i) { return null; }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent != null && END.equals(intent.getAction())) {
            if (call != null) call.end();
            else stopSelf();
            return START_NOT_STICKY;
        }
        try {
            getSystemService(NotificationManager.class).createNotificationChannel(new NotificationChannel(CH, "Calls with Karu", NotificationManager.IMPORTANCE_LOW));
            startForeground(NOTE, note(), ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE);
        } catch (RuntimeException e) {   // Android refused the microphone
            Toast.makeText(this, "Android didn't let Karu use the microphone", Toast.LENGTH_LONG).show();
            stopSelf();
            return START_NOT_STICKY;
        }
        if (call == null) begin();
        return START_NOT_STICKY;
    }

    private Notification note() {
        PendingIntent end = PendingIntent.getService(this, 1, new Intent(this, FloatCall.class).setAction(END), PendingIntent.FLAG_IMMUTABLE);
        return new Notification.Builder(this, CH).setSmallIcon(R.drawable.ic_mic).setContentTitle("On a call with Karu").setOngoing(true)
                .setContentIntent(PendingIntent.getActivity(this, 0, new Intent(this, TalkActivity.class), PendingIntent.FLAG_IMMUTABLE))
                .addAction(new Notification.Action.Builder(null, "End call", end).build()).build();
    }

    private void begin() {
        wm = ControlService.windows();
        if (wm == null) { stopSelf(); return; }
        self = this;
        showBubble();
        call = new CallSession(this, new CallSession.Events() {
            @Override public void state(String s) {
                speaking = s.equals("speaking");
                bear.setState(s.equals("listening") ? "listen" : s.equals("speaking") ? "speak" : "think", false);
            }
            @Override public void partial(String words) { if (control == null) show("You: " + words); }
            @Override public void heard(String words) { said = ""; if (control == null) show("You: " + words); }
            @Override public void say(String piece) {
                said = (said + " " + piece).trim();
                if (control == null) show(said);
            }
            @Override public void reply(JSONObject r) { said = ""; act(r.optJSONObject("action")); }
            @Override public void level(float v) { bear.voice(v); }
            @Override public void ended(String why) {
                call = null;
                ControlService.cancel();   // nobody left to see it or say stop
                if (why != null && !why.startsWith("Call ended")) Toast.makeText(FloatCall.this, why, Toast.LENGTH_LONG).show();
                stopSelf();
            }
        });
        call.start(Actions.mediaState(this));
    }

    /** A call's answer, as TalkActivity does it, but over another app: what needs Karu's screen opens it. */
    private void act(JSONObject a) {
        String type = a == null ? "" : a.optString("type");
        switch (type) {
            case "":
                return;
            case "control":
                if (!ControlService.start(a.optString("session"))) tell("Voice control isn't running. Switch it off and on in Android's accessibility settings.");
                return;
            case "play": {
                JSONArray ts = a.optJSONArray("tracks");
                List<JSONObject> songs = new ArrayList<>();
                for (int i = 0; ts != null && i < ts.length(); i++) songs.add(ts.optJSONObject(i));
                PlayerService.play(this, songs, 0);
                return;
            }
            case "call": case "wa_call":   // a real phone call: this one steps aside
                if (call != null) call.end();
                // fall through
            case "sms": case "tab":   // needs Karu's screen (Send / Cancel, a page)
                ControlService.launch(this, new Intent(this, TalkActivity.class).setAction(TalkActivity.ACTION_DO)
                        .putExtra("action", a.toString()).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
                return;
            default:
                String problem = Actions.run(ControlService.launcher(this), a);
                if (problem != null) tell(problem);
        }
    }

    private void tell(String s) {
        show(s);
        if (call != null) call.say(s);
    }

    @Override
    public void onDestroy() {
        self = null;
        if (call != null) call.end();
        main.removeCallbacksAndMessages(null);
        if (root != null) try { wm.removeView(root); } catch (RuntimeException ignored) {}
        if (bear != null) bear.destroy();
        super.onDestroy();
    }

    // ---------------- Karu in the corner ----------------

    private void show(String text) {
        if (line == null || text.isEmpty()) return;
        line.setText(text);
        card.setVisibility(View.VISIBLE);
        main.removeCallbacks(fold);
        main.postDelayed(fold, CARD_MS);
    }

    private void showControl(String step, boolean ask) {
        if (root == null) return;
        control = step;
        asking = ask && step != null;
        pillsFor();
        if (step != null) show("🐻  " + step);
        else main.postDelayed(fold, CARD_MS);
    }

    private void pillsFor() {
        pills.removeAllViews();
        if (asking) {
            pills.addView(pill("No", false, v -> ControlService.answer(false)));
            pills.addView(pill("Yes", true, v -> ControlService.answer(true)));
        } else if (control != null) {
            pills.addView(pill("Stop", false, v -> ControlService.cancel()));
        } else if (open) {
            pills.addView(pill("Open Karu", false, v -> {
                ControlService.launch(this, new Intent(this, TalkActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
                if (call != null) call.end();
            }));
            pills.addView(pill("End call", true, v -> { if (call != null) call.end(); }));
        }
        pills.setVisibility(pills.getChildCount() > 0 ? View.VISIBLE : View.GONE);
    }

    private void showBubble() {
        int maxW = Ui.dp(this, 230);
        card = Ui.vbox(this);
        GradientDrawable bg = Ui.round(this, 0xF0141A3A, 18);
        bg.setStroke(Ui.dp(this, 1), 0x66FFD54A);
        card.setBackground(bg);
        card.setPadding(Ui.dp(this, 12), Ui.dp(this, 8), Ui.dp(this, 12), Ui.dp(this, 8));
        line = Ui.text(this, "Calling Karu…", 14, Ui.TEXT);
        line.setMaxWidth(maxW);
        line.setMaxLines(5);
        line.setEllipsize(android.text.TextUtils.TruncateAt.START);   // the latest words
        card.addView(line);
        pills = Ui.hbox(this);
        pills.setGravity(Gravity.END);
        pills.setPadding(0, Ui.dp(this, 6), 0, 0);
        pills.setVisibility(View.GONE);
        card.addView(pills);

        bear = new KaruStage(this, () -> {});
        bear.setState("think", false);
        Grip grip = new Grip(this);
        grip.addView(bear, new FrameLayout.LayoutParams(-1, -1));

        root = Ui.hbox(this);
        root.setGravity(Gravity.CENTER_VERTICAL);
        root.addView(card);
        root.addView(grip, new LinearLayout.LayoutParams(Ui.dp(this, 84), Ui.dp(this, 96)));

        lp = new WindowManager.LayoutParams(WindowManager.LayoutParams.WRAP_CONTENT, WindowManager.LayoutParams.WRAP_CONTENT,
                WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY, WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE, PixelFormat.TRANSLUCENT);
        lp.gravity = Gravity.TOP | Gravity.END;
        lp.x = Ui.dp(this, 6);
        lp.y = Math.round(getResources().getDisplayMetrics().heightPixels * 0.55f);
        try {
            wm.addView(root, lp);
        } catch (RuntimeException e) {
            root = null;
            stopSelf();
        }
        show("Calling Karu…");
    }

    private TextView pill(String label, boolean primary, View.OnClickListener click) {
        TextView t = Ui.text(this, label, 14, primary ? Ui.BG : Ui.TEXT);
        t.setTypeface(Ui.MEDIUM);
        t.setGravity(Gravity.CENTER);
        t.setPadding(Ui.dp(this, 14), Ui.dp(this, 7), Ui.dp(this, 14), Ui.dp(this, 7));
        t.setBackground(Ui.touch(this, primary ? Ui.gold(this, 16) : Ui.round(this, 0x33FFFFFF, 16), 16));
        t.setOnClickListener(click);
        LinearLayout.LayoutParams l = new LinearLayout.LayoutParams(-2, -2);
        l.setMarginStart(Ui.dp(this, 6));
        t.setLayoutParams(l);
        return t;
    }

    private void tapped() {
        if (speaking && call != null) { call.stopTalking(); return; }
        open = !open || card.getVisibility() != View.VISIBLE;
        pillsFor();
        if (open) {
            card.setVisibility(View.VISIBLE);
            if (line.length() == 0) line.setText("On a call: just talk");
            main.removeCallbacks(fold);
        } else {
            card.setVisibility(control != null || asking ? View.VISIBLE : View.GONE);
        }
    }

    /** Moved to the other side: the card goes on the inside. */
    private void side(boolean toRight) {
        if (toRight == right) return;
        right = toRight;
        View grip = root.getChildAt(toRight ? 0 : 1);
        root.removeView(grip);
        root.addView(grip, toRight ? 1 : 0);
        lp.gravity = Gravity.TOP | (toRight ? Gravity.END : Gravity.START);
    }

    /** Takes every touch on the bear (his web page would eat them): tap, hold, drag. */
    @SuppressLint("ViewConstructor")
    private final class Grip extends FrameLayout {
        private final int slop = ViewConfiguration.get(getContext()).getScaledTouchSlop();
        private float downX, downY;
        private int startX, startY;
        private boolean dragging, held;
        private final Runnable hold = () -> {
            held = true;
            performHapticFeedback(HapticFeedbackConstants.LONG_PRESS);
            if (call != null) call.end();
        };

        Grip(Context c) { super(c); }

        @Override public boolean onInterceptTouchEvent(MotionEvent e) { return true; }

        @SuppressLint("ClickableViewAccessibility")
        @Override
        public boolean onTouchEvent(MotionEvent e) {
            switch (e.getActionMasked()) {
                case MotionEvent.ACTION_DOWN:
                    downX = e.getRawX(); downY = e.getRawY(); startX = lp.x; startY = lp.y;
                    dragging = held = false;
                    postDelayed(hold, 700);
                    return true;
                case MotionEvent.ACTION_MOVE:
                    float dx = e.getRawX() - downX, dy = e.getRawY() - downY;
                    if (!dragging && Math.hypot(dx, dy) > slop) { dragging = true; removeCallbacks(hold); }
                    if (dragging && !held) {
                        lp.x = startX + Math.round(right ? -dx : dx);   // (x counts from his side's edge)
                        lp.y = Math.max(0, startY + Math.round(dy));
                        try { wm.updateViewLayout(root, lp); } catch (RuntimeException ignored) {}
                    }
                    return true;
                case MotionEvent.ACTION_UP:
                case MotionEvent.ACTION_CANCEL:
                    removeCallbacks(hold);
                    if (held || root == null) return true;
                    if (dragging) {
                        int w = getResources().getDisplayMetrics().widthPixels;
                        side(e.getRawX() > w / 2f);
                        lp.x = Ui.dp(getContext(), 6);
                        try { wm.updateViewLayout(root, lp); } catch (RuntimeException ignored) {}
                    } else if (e.getActionMasked() == MotionEvent.ACTION_UP) {
                        tapped();
                    }
                    return true;
            }
            return true;
        }
    }
}
