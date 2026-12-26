package net.karu.phone;

import android.Manifest;
import android.app.Activity;
import android.app.KeyguardManager;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Insets;
import android.graphics.Paint;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Bundle;
import android.os.SystemClock;
import android.telephony.SmsManager;
import android.text.InputType;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowManager;
import android.view.inputmethod.EditorInfo;
import android.widget.Button;
import android.widget.EditText;
import android.widget.HorizontalScrollView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.IOException;
import java.util.ArrayList;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * The app: Karu's main screen (the dashboard's weather sky, Karu and the family's street behind a greeting, small notes,
 * what's playing and the conversation) and the other screens behind
 * a floating bar. Talking: tap Karu or the mic and talk (it stops when you do), or hold the mic while you talk.
 */
public class TalkActivity extends Activity {
    static final String ACTION_LISTEN = "net.karu.phone.LISTEN";
    static final String ACTION_WAKE = "net.karu.phone.WAKE";   // "Hey Karu ...": WakeService has the audio
    static final String ACTION_TAB = "net.karu.phone.TAB";   // from a notification: open that screen
    static final String ACTION_CALL = "net.karu.phone.CALL";   // the power button, when the call can't float (locked): call mode here
    static final String ACTION_DO = "net.karu.phone.DO";   // a floating call's answer that needs this screen (extra "action")
    static final int BG = Ui.BG, CARD = Ui.CARD, ACCENT = Ui.ACCENT, TEXT = Ui.TEXT, DIM = Ui.DIM;   // (SetupActivity's too)

    enum State { IDLE, LISTENING, THINKING, SPEAKING }

    private static final int LOCAL_REPLY_MS = 6000;   // a command's words, one way or the other: more means no signal
    private final ExecutorService exec = Executors.newCachedThreadPool();
    private Speaker speaker;
    private volatile Recorder recorder;
    private State state = State.IDLE;
    private long downAt;
    private boolean pressStarted, listenAfterPermission;
    private JSONObject pendingSms;
    // each turn (a tap, "Hey Karu", typed words, a button) has a number: a reply to an older one, still on its way, is dropped
    private volatile int turnNo;
    private volatile boolean cutOff;   // this turn began while Karu was answering: a bare "stop" just stops him
    // the start of a sentence that wasn't over ("Oh, okay, and..."): held, sent with the rest (X-Phone-Before), twice at most
    private volatile String held;
    private boolean again;
    // call mode: one open line to Karu (CallSession), no tap per turn
    private CallSession call;
    private android.widget.Button callBtn;
    private TextView callBubble;   // what he's saying this turn, growing   // listening again by itself after a reply: hearing nothing just ends the conversation
    static final java.util.regex.Pattern BYE = java.util.regex.Pattern.compile(
            "\\b(?:thanks|thank you|bye|goodbye|good night|that's all|that is all|that's it|see you|later|never ?mind|nothing)\\b[.!]*$");
    private int heldTimes;
    /** Said to cut Karu off ("stop", "be quiet", "that's enough"): nothing more to do. As wake.js's STOP_RE. */
    static final java.util.regex.Pattern STOP = java.util.regex.Pattern.compile("^(?:(?:ok|okay|no|oh|hey|please|karu|flick)\\s+)*"
            + "(?:stop(?:\\s+(?:it|that|talking|there))?|be quiet|quiet|shut up|enough|that(?:s| is) enough|wait|hold on|cancel|never ?mind|shh+|silence"
            + "|ok thanks|thanks thats (?:it|enough)|got it)(?:\\s+(?:please|karu|now|then))*$");

    static boolean stopOnly(String words) {
        String n = words.toLowerCase(java.util.Locale.ROOT).replaceAll("['\u2019]", "").replaceAll("[^a-z0-9 ]+", " ").trim().replaceAll("\\s+", " ");
        return STOP.matcher(n).matches();
    }

    /** Karu is thinking or talking: what happens now cuts him off. */
    private void cut() {
        cutOff = state == State.SPEAKING || state == State.THINKING;
        turnNo++;
        speaker.stop();
    }


    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        speaker = new Speaker(this);
        setContentView(build());
        showTab("talk");
        setState(State.IDLE, "");
        SyncJob.schedule(this);
        AlertService.start(this);
        handle(getIntent());
    }

    @Override
    protected void onNewIntent(Intent i) {
        super.onNewIntent(i);
        setIntent(i);
        handle(i);
    }

    @Override
    protected void onDestroy() {
        if (call != null) call.end();
        if (current != null) current.hidden();   // stops the Server screen's refresh, lets go of the player
        PlayerService.listener = null;
        Recorder r = recorder;
        recorder = null;
        if (r != null) r.stop();
        speaker.stop();
        if (stage != null) stage.destroy();
        exec.shutdown();
        super.onDestroy();
    }

    /** Back on the main thread, unless the screen is gone meanwhile (Back pressed while listening or thinking). */
    void ui(Runnable r) {
        runOnUiThread(() -> { if (!isDestroyed()) r.run(); });
    }

    private void handle(Intent i) {
        if (!Karu.configured(this)) {
            startActivity(new Intent(this, SetupActivity.class));
            return;
        }
        String a = i == null ? null : i.getAction();
        if (ACTION_TAB.equals(a)) {
            showTab(i.getStringExtra("tab"));
            String q = i.getStringExtra("q");
            if (q != null && current != null) {
                try { current.open(new JSONObject().put("q", q)); } catch (JSONException ignored) {}
            }
            return;
        }
        if (ACTION_CALL.equals(a)) {
            showTab("talk");
            if (call == null) startCall();
            return;
        }
        if (ACTION_DO.equals(a)) {
            showTab("talk");
            try {
                JSONObject action = new JSONObject(i.getStringExtra("action"));
                String type = action.optString("type");
                if (type.equals("sms")) showSms(action);
                else if (afterSpeech(type)) doAfterSpeech(type, action);
                else act(action);
            } catch (JSONException | NullPointerException ignored) {
            }
            return;
        }
        if (ACTION_WAKE.equals(a)) {
            showTab("talk");
            cut();
            setState(State.LISTENING, "");
            followWake();
            return;
        }
        boolean asked = Intent.ACTION_ASSIST.equals(a) || Intent.ACTION_VOICE_COMMAND.equals(a) || ACTION_LISTEN.equals(a);
        if (asked) showTab("talk");
        boolean opened = Intent.ACTION_MAIN.equals(a) && tab.equals("talk") && Karu.prefs(this).getBoolean("listen_on_open", true);
        if ((asked || opened) && state == State.IDLE) startListening(false);
    }

    /** No signal: what the phone can do alone, from the words it heard; the rest waits for you to ask again. */
    private void noServer(String words, String media) {
        JSONObject done = LocalCommands.fast(this, words, media, true);
        if (done == null) done = LocalCommands.offline(this, words);
        if (done != null) {
            JSONObject answer = done;
            ui(() -> reply(answer, true));
            LocalCommands.tell(this, words, done.optString("reply"));
            return;
        }
        ui(() -> {
            bubble(words, true);
            setState(State.IDLE, "I can't do that without signal.");
        });
        if (Karu.prefs(this).getBoolean("speak", true)) exec.execute(() -> speaker.say("I can't do that without signal."));
    }

    /** After "Hey Karu": WakeService has the microphone; the words appear here until the sentence is over. */
    private void followWake() {
        byte[] said = WakeService.take();
        if (said != null) {
            unlocked(() -> talk(said, null));   // said aloud to a locked phone: anyone could have, so the owner unlocks first
            return;
        }
        if (!WakeService.capturing) {
            if (state == State.LISTENING) setState(State.IDLE, "Didn't hear anything");
            return;
        }
        if (!WakeService.partial.isEmpty()) caption.setText(WakeService.partial);
        caption.postDelayed(this::followWake, 150);
    }

    // ---------------- the turn: listen -> /phone/talk -> show, say, act ----------------

    private void startListening(boolean hold) {
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            listenAfterPermission = true;
            requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, 1);
            return;
        }
        cut();
        Recorder r = new Recorder(this, hold);
        recorder = r;
        setState(State.LISTENING, hold ? "Listening… let go when done" : "Listening…");
        exec.execute(() -> {
            String start = held;
            Thread live = LiveText.start(this, r::soFar, new LiveText.Show() {
                @Override public void text(String words) {
                    ui(() -> { if (recorder == r) caption.setText(start == null ? words : start + " " + words); });
                }
                @Override public void text(String words, int bytes) { r.heard(words, bytes); text(words); }   // (when it may stop)
            });
            byte[] pcm = r.record(v -> ui(() -> mic.setLevel(v)));   // (the ring on the mic follows your voice)
            live.interrupt();
            ui(() -> {
                recorder = null;
                String h = held;
                boolean auto = again;
                again = false;
                if (pcm == null && h != null) { held = null; talk(null, h, true); }   // nothing more after "...and": that, then
                else if (pcm == null) setState(State.IDLE, auto ? "" : "Didn't hear anything");   // (a conversation just ends)
                else talk(pcm, null);
            });
        });
    }

    /** One of pcm (what was said) or text (typed, or a reply button). */
    private void talk(byte[] pcm, String text) { talk(pcm, text, pcm != null); }

    /** Not over yet ("..., and..."): hold what was said and listen on for the rest. */
    private void listenOn(String heard) {
        held = heard;
        heldTimes++;
        setState(State.IDLE, "");
        caption.setText(heard + " \u2026");
        startListening(false);
    }

    /** spoken: said aloud (pcm, or words held from before), so heard words show and he may listen again after. */
    private void talk(byte[] pcm, String text, boolean spoken) {
        int my = ++turnNo;
        boolean cut = cutOff;
        cutOff = false;
        String before = pcm != null ? held : null;   // (sent with this audio; held is gone either way)
        held = null;
        String moreOk = pcm != null && heldTimes < 2 ? "1" : "";
        if (before == null) heldTimes = 0;
        String beforeHdr = before == null ? "" : android.net.Uri.encode(before);
        if (text != null) bubble(text, true);
        else Speaker.ack(this);   // you've finished talking: "got it" at once, and Karu perks up (karu.js, listen -> think)
        setState(State.THINKING, "Thinking…");
        String lang = Karu.prefs(this).getString("lang", "en");
        exec.execute(() -> {
            try {
                String media = Actions.mediaState(this);   // "pause" means the phone's music if it's playing here
                String here = null;
                if (pcm != null && lang.equals("en")) {
                    long t0 = System.nanoTime();
                    here = LocalSpeech.hear(this, pcm);
                    Recorder.lastTurn += String.format(java.util.Locale.ROOT, " local=%.1fs", (System.nanoTime() - t0) / 1e9);
                    if (here != null && here.isEmpty()) here = null;
                }
                if (here != null && cut && stopOnly(here)) {   // "stop": he has, that's all
                    ui(() -> { if (my == turnNo) setState(State.IDLE, ""); });
                    return;
                }
                if (here != null) {
                    String words = here;
                    ui(() -> { if (state == State.THINKING) caption.setText(words); });
                    JSONObject done = LocalCommands.fast(this, words, media, false);
                    if (done != null) {   // done here: no server in it at all
                        ui(() -> { if (my == turnNo) reply(done, true); });
                        LocalCommands.tell(this, words, done.optString("reply"));
                        return;
                    }
                    try {
                        JSONObject first = Karu.parse(Karu.request(this, "POST", "/phone/talk", "application/json",
                                new JSONObject().put("text", here).put("local", true).toString().getBytes(java.nio.charset.StandardCharsets.UTF_8),
                                LOCAL_REPLY_MS, "X-Phone-Media", media, "X-Phone-Turn", Recorder.lastTurn, "X-Phone-Cut", cut ? "1" : "",
                                "X-Phone-Before", beforeHdr, "X-Phone-More-Ok", moreOk));
                        if (first.optBoolean("more")) { ui(() -> { if (my == turnNo) listenOn(first.optString("heard")); }); return; }
                        if (!first.optBoolean("need_audio")) { ui(() -> { if (my == turnNo) reply(first, true); }); return; }
                    } catch (IOException e) {
                        noServer(words, media);
                        return;
                    }
                }
                String heardHere = here;
                Turn turn = new Turn(spoken, my);
                JSONObject r;
                try {
                    r = pcm != null
                        ? Karu.lines(this, "/phone/talk?language=" + lang, "application/octet-stream", pcm, 180000, turn,
                                "X-Phone-Media", media, "X-Phone-Turn", Recorder.lastTurn, "X-Phone-Stream", "1", "X-Phone-Cut", cut ? "1" : "",
                                "X-Phone-Before", beforeHdr, "X-Phone-More-Ok", moreOk)
                        : Karu.lines(this, "/phone/talk", "application/json",
                                new JSONObject().put("text", text).toString().getBytes(java.nio.charset.StandardCharsets.UTF_8), 180000, turn,
                                "X-Phone-Media", media, "X-Phone-Stream", "1");
                } catch (IOException e) {
                    turn.end();   // what already came is still said
                    if (heardHere == null || turn.live != null) throw e;
                    noServer(heardHere, media);
                    return;
                }
                turn.finish(r);
                JSONObject answer = r;
                if (r.optBoolean("more")) { ui(() -> { if (my == turnNo) listenOn(answer.optString("heard")); }); return; }
                ui(() -> { if (my == turnNo) reply(answer, spoken, turn); });
            } catch (IOException | JSONException e) {
                ui(() -> { if (my == turnNo) setState(State.IDLE, e.getMessage() != null ? e.getMessage() : "Can't reach Karu"); });
            }
        });
    }

    /** One reply as /phone/talk streams it (X-Phone-Stream): the words heard shown at once, then Karu's sentences
     *  shown and spoken as they come, so he starts talking while the server's model still writes the rest. */
    private final class Turn implements Karu.Line {
        final boolean spoken;
        final StringBuilder text = new StringBuilder();
        final java.util.concurrent.CountDownLatch said = new java.util.concurrent.CountDownLatch(1);
        volatile Speaker.Live live;
        volatile boolean heardShown;
        TextView bubble;   // (main thread)

        final int my;

        Turn(boolean spoken, int my) { this.spoken = spoken; this.my = my; }

        @Override public void on(JSONObject d) {
            if (my != turnNo) return;   // cut off: a newer turn has begun
            if (d.has("reply")) return;   // the whole answer, last: reply() takes it
            String f = d.optString("filler");
            if (!f.isEmpty()) { voice().add(f + " "); return; }   // "Let me look that up." while it's slow: said, not shown
            String t = d.optString("t");
            if (t.isEmpty()) {
                String h = d.optString("heard");
                if (spoken && !h.isEmpty()) { heardShown = true; ui(() -> bubble(h, true)); }
                return;
            }
            boolean first = text.length() == 0;
            text.append(t);
            String sofar = text.toString().trim();
            Speaker.Live l = voice();
            if (first) ui(() -> bubble = bubble(sofar, false));
            else ui(() -> { if (bubble != null) bubble.setText(sofar); });
            l.add(t);
        }

        /** Karu's voice for this reply, started on its first words (a filler, or the reply itself). */
        private Speaker.Live voice() {
            if (live != null) return live;
            Speaker.Live l = new Speaker.Live();
            live = l;
            boolean speak = Karu.prefs(TalkActivity.this).getBoolean("speak", true);
            if (speak) exec.execute(() -> { speaker.say(l); said.countDown(); });
            else said.countDown();
            if (speak) ui(() -> setState(State.SPEAKING, ""));
            return l;
        }

        void end() { Speaker.Live l = live; if (l != null) l.end(); }

        /** The whole answer came: what wasn't streamed (after a filler) is said too, then the voice ends. */
        void finish(JSONObject r) {
            Speaker.Live l = live;
            if (l != null && text.length() == 0 && !r.optString("reply").isEmpty()) l.add(r.optString("reply"));
            end();
        }
    }

    private void reply(JSONObject r, boolean spoken) { reply(r, spoken, null); }

    /** turn: the reply already streamed in, partly shown and said. */
    private void reply(JSONObject r, boolean spoken, Turn turn) {
        String heard = r.optString("heard"), say = r.optString("reply");
        boolean streamed = turn != null && turn.live != null;
        if (heard.isEmpty()) { setState(State.IDLE, "Didn't catch that. Try again."); return; }
        if (spoken && (turn == null || !turn.heardShown)) bubble(heard, true);
        if (!say.isEmpty()) { if (streamed && turn.bubble != null) turn.bubble.setText(say); else bubble(say, false); }
        showButtons(r.optJSONArray("buttons"));
        JSONObject action = r.optJSONObject("action");
        String type = action == null ? "" : action.optString("type");
        if (type.equals("sms")) showSms(action);
        else if (type.equals("alarm") || type.equals("timer") || type.equals("media") || type.equals("play") || type.equals("tab")) act(action);
        else if (!type.isEmpty() && !afterSpeech(type)) unlocked(() -> act(action));
        if (say.isEmpty() || !Karu.prefs(this).getBoolean("speak", true)) {
            setState(State.IDLE, "");
            if (afterSpeech(type)) doAfterSpeech(type, action);
            return;
        }
        setState(State.SPEAKING, "");
        exec.execute(() -> {
            if (streamed) { try { turn.said.await(); } catch (InterruptedException ignored) {} }
            else speaker.say(say);
            ui(() -> {
                boolean done = state == State.SPEAKING;   // (not stopped or interrupted meanwhile)
                if (done) setState(State.IDLE, "");
                if (afterSpeech(type)) doAfterSpeech(type, action);
                // a conversation: after he answers he listens again, no tap needed (as the dashboard does), until you
                // say goodbye or say nothing; not over the phone's own music, which listening would pause
                else if (done && spoken && !BYE.matcher(heard.toLowerCase(java.util.Locale.ROOT)).find()
                        && !type.equals("play") && !type.equals("media") && !PlayerService.playing) { again = true; startListening(false); }
            });
        });
    }

    // ---------------- phone actions (only after the phone is unlocked) ----------------

    private void unlocked(Runnable then) {
        KeyguardManager km = getSystemService(KeyguardManager.class);
        if (!km.isKeyguardLocked()) { then.run(); return; }
        km.requestDismissKeyguard(this, new KeyguardManager.KeyguardDismissCallback() {
            @Override public void onDismissSucceeded() { then.run(); }
        });
    }

    private void call(JSONObject a) {
        unlocked(() -> {
            Uri tel = Uri.fromParts("tel", a.optString("number"), null);
            boolean can = checkSelfPermission(Manifest.permission.CALL_PHONE) == PackageManager.PERMISSION_GRANTED;
            startActivity(new Intent(can ? Intent.ACTION_CALL : Intent.ACTION_DIAL, tel));
        });
    }

    private static boolean afterSpeech(String type) {
        return type.equals("call") || type.equals("wa_call") || type.equals("control") || type.equals("control_answer");
    }

    private void doAfterSpeech(String type, JSONObject a) {
        switch (type) {
            case "call": call(a); break;
            case "wa_call": whatsappCall(a); break;
            case "control": control(a); break;
            default:   // the yes or no to what Karu asked, with this screen out of the way of what it's about
                Actions.run(this, a);
                moveTaskToBack(true);
        }
    }

    /** "Open Reddit and ...", "scroll down", "tap send": this screen steps aside and ControlService takes over. */
    private void control(JSONObject a) {
        if (!ControlService.allowed(this)) {
            String no = "Voice control is off. Turn on Karu voice control in Android's accessibility settings first.";
            bubble(no, false);
            if (Karu.prefs(this).getBoolean("speak", true)) exec.execute(() -> speaker.say(no));
            startActivity(new Intent(android.provider.Settings.ACTION_ACCESSIBILITY_SETTINGS));
            return;
        }
        unlocked(() -> {
            if (ControlService.start(a.optString("session"))) moveTaskToBack(true);
            else bubble("Voice control isn't running. Switch it off and on in Android's accessibility settings.", false);
        });
    }

    private void whatsappCall(JSONObject a) {
        unlocked(() -> {
            Intent i = Actions.whatsappCall(this, a);
            try {
                if (i != null) { startActivity(i); return; }
            } catch (android.content.ActivityNotFoundException ignored) {
            }
            String no = "I can't find " + a.optString("name") + " on WhatsApp on this phone.";
            bubble(no, false);
            if (Karu.prefs(this).getBoolean("speak", true)) exec.execute(() -> speaker.say(no));
        });
    }

    private void act(JSONObject a) {
        String type = a.optString("type");
        if (type.equals("tab")) {
            showTab(a.optString("tab"));
            if (current != null && a.has("q")) current.open(a);
            return;
        }
        if (type.equals("play")) {   // "play X on my phone": Karu's music on this phone's player
            JSONArray ts = a.optJSONArray("tracks");
            java.util.List<JSONObject> songs = new ArrayList<>();
            for (int i = 0; ts != null && i < ts.length(); i++) songs.add(ts.optJSONObject(i));
            PlayerService.play(this, songs, 0);
            return;
        }
        String problem = Actions.run(this, a);
        if (problem != null) bubble(problem, false);
    }

    // ---------------- the hub: Talk and the other screens, a bar at the bottom ----------------

    private static final String[][] TABS = {{"talk", "🐻", "Karu"}, {"guide", "🧭", "Guide"}, {"lists", "🛒", "Lists"}, {"calendar", "📅", "Calendar"}, {"music", "🎵", "Music"},
            {"photos", "🖼", "Photos"}, {"files", "📁", "Files"}, {"home", "🏠", "Home"}, {"server", "🖥", "Server"}};
    private final java.util.Map<String, Page> pages = new java.util.HashMap<>();
    private android.widget.FrameLayout content;
    private LinearLayout nav;
    private View talkView;
    private Page current;
    private String tab = "talk";

    void showTab(String want) {
        String t = "talk";
        for (String[] x : TABS) if (x[0].equals(want)) t = want;
        if (current != null) current.hidden();
        Page p = null;
        View v = talkView;
        if (!t.equals("talk")) {
            p = pages.get(t);
            if (p == null) {
                switch (t) {
                    case "guide": p = new GuidePage(this); break;
                    case "lists": p = new ListsPage(this); break;
                    case "calendar": p = new CalendarPage(this); break;
                    case "music": p = new MusicPage(this); break;
                    case "photos": p = new PhotosPage(this); break;
                    case "files": p = new FilesPage(this); break;
                    case "home": p = new HomePage(this); break;
                    default: p = new ServerPage(this); break;
                }
                pages.put(t, p);
            }
            v = p.view();
        }
        if (v.getParent() == null) content.addView(v, new android.widget.FrameLayout.LayoutParams(-1, -1));
        for (int i = 0; i < content.getChildCount(); i++) content.getChildAt(i).setVisibility(content.getChildAt(i) == v ? View.VISIBLE : View.GONE);
        current = p;
        tab = t;
        for (int i = 0; i < nav.getChildCount(); i++) {
            LinearLayout item = (LinearLayout) nav.getChildAt(i);
            boolean on = TABS[i][0].equals(t);
            item.getChildAt(0).setBackground(on ? Ui.round(this, Ui.CARD2, 16) : null);
            item.getChildAt(1).setVisibility(on ? View.VISIBLE : View.INVISIBLE);
            item.setAlpha(on ? 1f : 0.7f);
        }
        if (p != null) p.shown();
        stage.setVisibility(t.equals("talk") ? View.VISIBLE : View.GONE);   // the other screens keep the aurora
        if (t.equals("talk")) { stage.resume(); loadGlance(); } else { stage.pause(); glanceTick.removeCallbacks(glanceAgain); }
    }

    @Override
    public void onBackPressed() {
        if (current != null && current.back()) return;
        if (!tab.equals("talk")) showTab("talk");
        else super.onBackPressed();
    }

    private java.util.function.Consumer<Intent> picked;

    /** For a screen: start a picker (Files' "Upload") and get its answer, null if cancelled. */
    void pick(Intent i, java.util.function.Consumer<Intent> then) {
        picked = then;
        startActivityForResult(i, 7);
    }

    @Override
    protected void onActivityResult(int req, int res, Intent data) {
        super.onActivityResult(req, res, data);
        java.util.function.Consumer<Intent> then = picked;
        picked = null;
        if (req == 7 && then != null) then.accept(res == RESULT_OK ? data : null);
    }

    /** The floating glass bar: icons, the open screen's name under its icon. */
    private LinearLayout buildNav() {
        LinearLayout bar = Ui.hbox(this);
        bar.setBackground(Ui.glass(this, 28));
        bar.setPadding(dp(6), dp(6), dp(6), dp(4));
        for (String[] x : TABS) {
            LinearLayout item = Ui.vbox(this);
            item.setGravity(Gravity.CENTER);
            item.setPadding(0, dp(4), 0, dp(2));
            item.setBackground(Ui.touch(this, null, 18));
            TextView icon = Ui.text(this, x[1], 20, Ui.TEXT);
            icon.setGravity(Gravity.CENTER);
            icon.setPadding(dp(5), dp(2), dp(5), dp(2));   // (nine screens now: narrower, so they fit)
            TextView label = Ui.text(this, x[2], 10, Ui.ACCENT);
            label.setGravity(Gravity.CENTER);
            label.setSingleLine(true);
            item.addView(icon);
            item.addView(label);
            item.setOnClickListener(v -> showTab(x[0]));
            bar.addView(item, new LinearLayout.LayoutParams(0, -2, 1));
        }
        return bar;
    }

    private void showSms(JSONObject a) {
        pendingSms = a;
        actionText.setText("To " + a.optString("name") + " (" + a.optString("number") + ")\n\n" + a.optString("body"));
        actionCard.setVisibility(View.VISIBLE);
    }

    private void sendSms() {
        JSONObject a = pendingSms;
        if (a == null) return;
        if (checkSelfPermission(Manifest.permission.SEND_SMS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.SEND_SMS}, 2);
            return;
        }
        unlocked(() -> {
            SmsManager sms = getSystemService(SmsManager.class);
            ArrayList<String> parts = sms.divideMessage(a.optString("body"));
            sms.sendMultipartTextMessage(a.optString("number"), null, parts, null, null);
            pendingSms = null;
            actionCard.setVisibility(View.GONE);
            bubble("Sent to " + a.optString("name") + ".", false);
        });
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] perms, int[] res) {
        boolean ok = res.length > 0 && res[0] == PackageManager.PERMISSION_GRANTED;
        if (code == 1 && listenAfterPermission) {
            listenAfterPermission = false;
            if (ok) startListening(false); else setState(State.IDLE, "Karu needs the microphone to hear you");
        }
        if (code == 2 && ok) sendSms();
    }

    // ---------------- screen ----------------

    private void setState(State s, String msg) {
        state = s;
        mic.setState(s);
        caption.setText(!msg.isEmpty() ? msg : s == State.LISTENING ? "I'm listening…" : s == State.THINKING ? "Thinking…"
                : s == State.SPEAKING ? "" : "Tap me to talk, or hold the mic");
        caption.setVisibility(caption.getText().length() == 0 ? View.INVISIBLE : View.VISIBLE);
        stage.setState(karuState(), PlayerService.playing);
        if (s == State.IDLE) getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        else getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
    }

    /** What Karu is doing on his stage: listening, thinking, talking; else dancing to the phone's music, or asleep at night. */
    private String karuState() {
        if (state == State.LISTENING) return "listen";
        if (state == State.THINKING) return "think";
        if (state == State.SPEAKING) return "speak";
        if (PlayerService.playing) return "dance";
        int h = java.time.LocalTime.now(java.time.ZoneId.systemDefault()).getHour();
        return h >= 23 || h < 6 ? "sleep" : "wait";
    }

    private static final int SHOWN = 4;   // bubbles under Karu; older ones fold away
    private boolean earlierOpen;

    private TextView bubble(String text, boolean mine) {
        TextView t = Ui.text(this, text, 16, mine ? Ui.BG : Ui.TEXT);
        t.setTextIsSelectable(true);
        t.setLineSpacing(0, 1.1f);
        t.setPadding(dp(16), dp(11), dp(16), dp(11));
        t.setBackground(mine ? Ui.gold(this, 20) : Ui.glass(this, 20));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-2, -2);
        lp.gravity = mine ? Gravity.END : Gravity.START;
        lp.setMargins(mine ? dp(48) : 0, dp(5), mine ? 0 : dp(48), dp(5));
        log.addView(t, lp);
        foldLog();
        scroll.post(() -> scroll.smoothScrollTo(0, Math.max(0, log.getBottom() - scroll.getHeight() + dp(12))));
        return t;
    }

    private void foldLog() {
        int n = log.getChildCount(), hidden = earlierOpen ? 0 : Math.max(0, n - SHOWN);
        for (int i = 0; i < n; i++) log.getChildAt(i).setVisibility(i < hidden ? View.GONE : View.VISIBLE);
        earlier.setVisibility(n > SHOWN ? View.VISIBLE : View.GONE);
        earlier.setText(earlierOpen ? "Show less" : "Earlier (" + hidden + ")");
    }

    private void showButtons(JSONArray bs) {
        chips.removeAllViews();
        ((View) chips.getParent()).setVisibility(bs == null || bs.length() == 0 ? View.GONE : View.VISIBLE);
        if (bs == null) return;
        for (int i = 0; i < bs.length(); i++) {
            JSONObject b = bs.optJSONObject(i);
            if (b == null) continue;
            String label = b.optString("label", b.optString("value")), value = b.optString("value", label);
            Button x = Ui.button(this, label, false);
            x.setOnClickListener(v -> { if (state == State.IDLE) { showButtons(null); talk(null, value); } });
            chips.addView(x);
        }
    }

    // ---------------- the main screen: greeting, notes, Karu and the street, the conversation ----------------

    private LinearLayout log, chips, actionCard, notes, musicStrip;
    private ScrollView scroll;
    private TextView caption, actionText, earlier, greeting, date, musicText;
    private MicButton mic;
    private HomeStage stage;
    private final android.os.Handler glanceTick = new android.os.Handler(android.os.Looper.getMainLooper());
    private final Runnable glanceAgain = this::loadGlance;

    private boolean toldDriveOff;

    /** Turned sideways in Karu: drive mode comes from ControlService's tilt watch; if voice control isn't on there's
     *  none, and nothing said so ("drive mode doesn't start when the screen gets horizontal"). */
    @Override
    public void onConfigurationChanged(android.content.res.Configuration cfg) {
        super.onConfigurationChanged(cfg);
        if (cfg.orientation != android.content.res.Configuration.ORIENTATION_LANDSCAPE || DriveMode.watching() || DriveMode.active()) return;
        if (!Karu.prefs(this).getBoolean("drive_auto", true) || !Karu.configured(this)) return;
        boolean on = ControlService.allowed(this);
        DriveMode.report(this, on ? "voice control switched on but not running" : "voice control is off");
        if (toldDriveOff) return;
        toldDriveOff = true;
        android.widget.Toast.makeText(this, on ? "Drive mode needs Karu voice control, which isn't running: switch it off and on in Settings → Accessibility."
                : "Drive mode needs Karu voice control, which is off: Settings → Accessibility → Karu voice control → On.", android.widget.Toast.LENGTH_LONG).show();
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (tab.equals("talk")) { stage.resume(); loadGlance(); }
        WakeService.sync(this);   // back after a restart, now that Android allows it
        LocalSpeech.fetch(this, false);
        LocalCommands.flush(this);
        KaruWidget.refresh(this);   // (the home-screen widget catches up)
    }

    @Override
    protected void onPause() {
        glanceTick.removeCallbacks(glanceAgain);
        stage.pause();
        super.onPause();
    }

    /** The tiles: /phone/glance every minute while the main screen is up. */
    private void loadGlance() {
        glanceTick.removeCallbacks(glanceAgain);
        if (!Karu.configured(this)) return;
        exec.execute(() -> {
            try {
                JSONObject g = Karu.getJson(this, "/phone/glance");
                ui(() -> showGlance(g));
            } catch (IOException ignored) {}
        });
        glanceTick.postDelayed(glanceAgain, 60000);
    }

    /** Karu stands in the gap between the top and the bottom parts, wherever that is now. */
    private void placeStage(View gap) {
        int[] g = new int[2], w = new int[2];
        gap.getLocationInWindow(g);
        stage.getLocationInWindow(w);
        stage.place(g[1] - w[1], gap.getHeight());
    }

    private void showGlance(JSONObject g) {
        greeting.setText(g.optString("greeting", "Hello") + ", " + g.optString("name", ""));
        JSONObject w = g.optJSONObject("weather"), nx = g.optJSONObject("next"), sv = g.optJSONObject("server");
        date.setText(g.optString("date") + (w == null ? "" : "  ·  " + w.optString("icon") + " " + w.optInt("temp") + "°"
                + (w.isNull("high") ? "" : "  ↑" + w.optInt("high") + "° ↓" + w.optInt("low") + "°")));
        // small notes only when there's something to say: the next thing on the calendar today or tomorrow, a server problem
        String when = nx == null ? "" : nx.optString("when");
        java.util.List<String[]> want = new java.util.ArrayList<>();   // icon, text, tab
        if (when.startsWith("Today") || when.startsWith("Tomorrow")) want.add(new String[]{"📅", when + " · " + nx.optString("title"), "calendar"});
        if (sv != null && !sv.optBoolean("ok")) want.add(new String[]{"🖥", sv.optString("text"), "server"});
        shownNotes = want;
        paintNotes();
        SkyView.set(this, g.optJSONObject("sky"));
        stage.people(g.optJSONObject("village"));
        JSONObject hm = g.optJSONObject("house_music");
        JSONObject mine = PlayerService.current();
        if (mine != null) musicText.setText((PlayerService.playing ? "▶ " : "⏸ ") + mine.optString("name") + " · " + mine.optString("artist") + "   (phone)");
        else if (hm != null && hm.optBoolean("playing")) musicText.setText("▶ " + hm.optString("title") + " · " + hm.optString("artist") + "   (house)");
        musicStrip.setVisibility(mine != null && PlayerService.playing || hm != null && hm.optBoolean("playing") ? View.VISIBLE : View.GONE);
        if (state == State.IDLE) stage.setState(karuState(), PlayerService.playing);
    }

    private java.util.List<String[]> shownNotes = new java.util.ArrayList<>();

    /** The notes not removed by hand. A removed one stays away until what it says changes (another event, another
     *  problem), or it goes and comes back; ✕ or a swipe removes one, "Clear all" every one and Karu's alerts too. */
    private void paintNotes() {
        android.content.SharedPreferences p = Karu.prefs(this);
        java.util.Set<String> gone = new java.util.HashSet<>(p.getStringSet("notes_gone", new java.util.HashSet<>())), now = new java.util.HashSet<>();
        notes.removeAllViews();
        int n = 0;
        for (String[] x : shownNotes) {
            String key = x[0] + x[1];
            now.add(key);
            if (gone.contains(key)) continue;
            notes.addView(note(x[0], x[1], x[2].equals("server") ? Ui.RED : 0, x[2], key));
            n++;
        }
        gone.retainAll(now);   // forget what isn't said any more, so it shows if it happens again
        p.edit().putStringSet("notes_gone", gone).apply();
        if (n >= 2) {
            TextView all = Ui.text(this, "Clear all", 13, Ui.ACCENT);
            all.setPadding(dp(8), dp(2), dp(8), dp(4));
            all.setGravity(Gravity.END);
            all.setOnClickListener(v -> {
                for (String[] x : shownNotes) gone.add(x[0] + x[1]);
                p.edit().putStringSet("notes_gone", gone).apply();
                AlertService.cancel(this, null);
                paintNotes();
            });
            notes.addView(all, new LinearLayout.LayoutParams(-1, -2));
        }
    }

    private void dismissNote(String key) {
        android.content.SharedPreferences p = Karu.prefs(this);
        java.util.Set<String> gone = new java.util.HashSet<>(p.getStringSet("notes_gone", new java.util.HashSet<>()));
        gone.add(key);
        p.edit().putStringSet("notes_gone", gone).apply();
        paintNotes();
    }

    /** A small glass note: an icon, one line, a coloured dot if it's a problem, ✕; a tap opens its screen, a
     *  sideways swipe removes it. */
    @SuppressWarnings("ClickableViewAccessibility")
    private View note(String icon, String text, int dot, String opens, String key) {
        LinearLayout n = Ui.hbox(this);
        n.setBackground(Ui.touch(this, Ui.glass(this, 18), 18));
        n.setPadding(dp(12), dp(8), dp(12), dp(8));
        n.addView(Ui.text(this, icon + "  ", 15, Ui.TEXT));
        TextView t = Ui.text(this, text, 14, Ui.TEXT);
        t.setSingleLine(true);
        t.setEllipsize(android.text.TextUtils.TruncateAt.END);
        n.addView(t, new LinearLayout.LayoutParams(0, -2, 1));
        if (dot != 0) {
            View d = new View(this);
            d.setBackground(Ui.round(this, dot, 5));
            n.addView(d, new LinearLayout.LayoutParams(dp(9), dp(9)));
        }
        TextView x = Ui.text(this, "✕", 16, Ui.DIM);
        x.setGravity(Gravity.CENTER);
        x.setContentDescription("Remove");
        x.setOnClickListener(v -> dismissNote(key));
        n.addView(x, new LinearLayout.LayoutParams(dp(40), dp(32)));
        n.setOnClickListener(v -> showTab(opens));
        float[] x0 = new float[1];
        boolean[] drag = new boolean[1];
        n.setOnTouchListener((v, e) -> {   // swipe sideways to remove; taps still open its screen
            switch (e.getActionMasked()) {
                case android.view.MotionEvent.ACTION_DOWN: x0[0] = e.getRawX(); drag[0] = false; return false;
                case android.view.MotionEvent.ACTION_MOVE:
                    float dx = e.getRawX() - x0[0];
                    if (!drag[0] && Math.abs(dx) > dp(20)) { drag[0] = true; v.setPressed(false); v.getParent().requestDisallowInterceptTouchEvent(true); }
                    if (drag[0]) { v.setTranslationX(dx); v.setAlpha(Math.max(.2f, 1 - Math.abs(dx) / v.getWidth())); return true; }
                    return false;
                case android.view.MotionEvent.ACTION_UP:
                case android.view.MotionEvent.ACTION_CANCEL:
                    if (!drag[0]) return false;
                    float d = e.getRawX() - x0[0];
                    if (e.getActionMasked() == android.view.MotionEvent.ACTION_UP && Math.abs(d) > v.getWidth() / 3f)
                        v.animate().translationX(Math.signum(d) * v.getWidth()).alpha(0).setDuration(150).withEndAction(() -> dismissNote(key)).start();
                    else v.animate().translationX(0).alpha(1).setDuration(150).start();
                    return true;
            }
            return false;
        });
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
        lp.setMargins(0, dp(3), 0, dp(3));
        n.setLayoutParams(lp);
        return n;
    }

    private View build() {
        getWindow().setStatusBarColor(Color.TRANSPARENT);
        getWindow().setNavigationBarColor(Color.TRANSPARENT);
        android.widget.FrameLayout window = new android.widget.FrameLayout(this);
        window.setBackgroundColor(Ui.BG);
        window.addView(new SkyView(this), new android.widget.FrameLayout.LayoutParams(-1, -1));   // the other screens' sky, a simpler main screen
        LinearLayout outer = Ui.vbox(this);
        window.addView(outer, new android.widget.FrameLayout.LayoutParams(-1, -1));
        outer.setOnApplyWindowInsetsListener((v, ins) -> {
            Insets b = ins.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.ime());
            v.setPadding(b.left + dp(14), b.top + dp(6), b.right + dp(14), b.bottom + dp(8));
            return WindowInsets.CONSUMED;
        });

        stage = new HomeStage(this, () -> {
            if (call != null) { if (state == State.SPEAKING) call.stopTalking(); return; }   // on a call, a tap stops him talking
            if (state == State.IDLE || state == State.SPEAKING) startListening(false);
            else if (state == State.LISTENING) { Recorder r = recorder; if (r != null) r.stop(); }
        });
        window.addView(stage, 1, new android.widget.FrameLayout.LayoutParams(-1, -1));   // over the aurora, under everything else
        speaker.level = v -> ui(() -> stage.voice(v));

        // the main screen: the greeting and small notes on top, Karu and the street in the open middle (the stage
        // behind shows through), the conversation and the talk row at the bottom
        LinearLayout root = Ui.vbox(this);
        LinearLayout head = Ui.hbox(this);
        head.setPadding(dp(4), dp(8), 0, dp(4));
        LinearLayout hello = Ui.vbox(this);
        greeting = Ui.title(this, "Hello");
        greeting.setTextSize(26);
        greeting.setShadowLayer(dp(6), 0, dp(1), 0x99000000);   // readable on a bright sky
        date = Ui.text(this, "", 15, Ui.TEXT);
        date.setShadowLayer(dp(5), 0, dp(1), 0x99000000);
        hello.addView(greeting);
        hello.addView(date);
        head.addView(hello, new LinearLayout.LayoutParams(0, -2, 1));
        head.addView(Ui.iconButton(this, "⚙", v -> startActivity(new Intent(this, SetupActivity.class))));
        root.addView(head);

        notes = Ui.vbox(this);
        root.addView(notes);
        musicStrip = Ui.hbox(this);
        musicStrip.setBackground(Ui.touch(this, Ui.glass(this, 22), 22));
        musicStrip.setPadding(dp(14), dp(10), dp(14), dp(10));
        musicText = Ui.text(this, "", 14, Ui.TEXT);
        musicText.setSingleLine(true);
        musicText.setEllipsize(android.text.TextUtils.TruncateAt.END);
        musicStrip.addView(Ui.text(this, "🎵  ", 16, Ui.TEXT));
        musicStrip.addView(musicText, new LinearLayout.LayoutParams(0, -2, 1));
        musicStrip.setOnClickListener(v -> showTab("music"));
        musicStrip.setVisibility(View.GONE);
        LinearLayout.LayoutParams ml = new LinearLayout.LayoutParams(-1, -2);
        ml.setMargins(0, dp(4), 0, dp(4));
        root.addView(musicStrip, ml);

        View gap = new View(this);   // Karu's stage: nothing of the app's own here, taps go through to him
        root.addView(gap, new LinearLayout.LayoutParams(-1, 0, 1));
        gap.addOnLayoutChangeListener((v, l, t, r, b, ol, ot, or, ob) -> placeStage(v));

        caption = Ui.text(this, "", 15, Ui.TEXT);   // under Karu: what he hears, "Thinking…"
        caption.setGravity(Gravity.CENTER);
        caption.setPadding(dp(16), dp(8), dp(16), dp(8));
        caption.setBackground(Ui.glass(this, 18));
        LinearLayout.LayoutParams cl = new LinearLayout.LayoutParams(-2, -2);
        cl.gravity = Gravity.CENTER_HORIZONTAL;
        cl.setMargins(0, dp(4), 0, dp(6));
        root.addView(caption, cl);

        scroll = new ScrollView(this) {   // the conversation: as tall as it is, at most 40% of the screen
            @Override protected void onMeasure(int w, int h) {
                int max = (int) (getResources().getDisplayMetrics().heightPixels * 0.4f);
                super.onMeasure(w, MeasureSpec.makeMeasureSpec(max, MeasureSpec.AT_MOST));
            }
        };
        scroll.setVerticalScrollBarEnabled(false);
        LinearLayout page = Ui.vbox(this);
        scroll.addView(page);
        root.addView(scroll, new LinearLayout.LayoutParams(-1, -2));
        earlier = Ui.text(this, "", 13, Ui.ACCENT);
        earlier.setPadding(dp(6), dp(8), dp(6), dp(4));
        earlier.setVisibility(View.GONE);
        earlier.setOnClickListener(v -> { earlierOpen = !earlierOpen; foldLog(); });
        page.addView(earlier);
        log = Ui.vbox(this);
        log.setPadding(0, 0, 0, dp(8));
        page.addView(log);

        actionCard = Ui.card(this);
        actionCard.setVisibility(View.GONE);
        actionCard.addView(Ui.text(this, "Send this text?", 13, Ui.DIM));
        actionText = Ui.text(this, "", 16, Ui.TEXT);
        actionText.setPadding(0, dp(6), 0, dp(10));
        actionCard.addView(actionText);
        LinearLayout row = Ui.hbox(this);
        Button send = Ui.button(this, "Send", true), cancel = Ui.button(this, "Cancel", false);
        send.setOnClickListener(v -> sendSms());
        cancel.setOnClickListener(v -> { pendingSms = null; actionCard.setVisibility(View.GONE); });
        row.addView(send);
        row.addView(cancel);
        actionCard.addView(row);
        root.addView(actionCard);

        HorizontalScrollView hs = new HorizontalScrollView(this);
        hs.setHorizontalScrollBarEnabled(false);
        hs.setVisibility(View.GONE);
        chips = Ui.hbox(this);
        hs.addView(chips);
        root.addView(hs);

        LinearLayout typeRow = Ui.hbox(this);
        typeRow.setPadding(0, dp(6), 0, dp(4));
        EditText input = Ui.field(this, "Message Karu…");
        input.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_CAP_SENTENCES);
        input.setImeOptions(EditorInfo.IME_ACTION_SEND);
        Runnable sendTyped = () -> {
            String t = input.getText().toString().trim();
            if (t.isEmpty() || state != State.IDLE) return;
            input.setText("");
            showButtons(null);
            talk(null, t);
        };
        input.setOnEditorActionListener((v, id, e) -> { sendTyped.run(); return true; });
        typeRow.addView(input, new LinearLayout.LayoutParams(0, -2, 1));
        callBtn = Ui.button(this, "\uD83D\uDCDE", false);   // call mode: talk freely, no taps
        callBtn.setOnClickListener(v -> { if (call != null) call.end(); else startCall(); });
        callBtn.setContentDescription("Call Karu");
        LinearLayout.LayoutParams clp = new LinearLayout.LayoutParams(dp(56), dp(56));
        clp.setMargins(dp(8), 0, 0, 0);
        typeRow.addView(callBtn, clp);
        mic = new MicButton(this);
        mic.setOnTouchListener(this::onMic);
        LinearLayout.LayoutParams mlp = new LinearLayout.LayoutParams(dp(56), dp(56));
        mlp.setMargins(dp(8), 0, 0, 0);
        typeRow.addView(mic, mlp);
        root.addView(typeRow);

        talkView = root;
        content = new android.widget.FrameLayout(this);
        content.addView(root, new android.widget.FrameLayout.LayoutParams(-1, -1));
        outer.addView(content, new LinearLayout.LayoutParams(-1, 0, 1));
        nav = buildNav();
        LinearLayout.LayoutParams nl = new LinearLayout.LayoutParams(-1, -2);
        nl.setMargins(0, dp(6), 0, 0);
        outer.addView(nav, nl);
        return window;
    }

    // ---------------- call mode ----------------

    private void startCall() {
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, 1);
            return;
        }
        FloatCall.end(this);   // one call at a time: this one
        cut();
        Recorder r = recorder;
        if (r != null) r.stop();
        showButtons(null);
        callBubble = null;
        callBtn.setText("\u2715");   // (hang up)
        callBtn.setContentDescription("End the call");
        call = new CallSession(this, new CallSession.Events() {
            @Override public void state(String s) {
                if (call == null) return;
                switch (s) {
                    case "connecting": setState(State.THINKING, "Calling Karu\u2026"); break;
                    case "listening": setState(State.LISTENING, "On a call: just talk"); break;
                    case "thinking": setState(State.THINKING, ""); break;
                    case "speaking": setState(State.SPEAKING, ""); break;
                }
            }
            @Override public void partial(String words) { if (call != null) caption.setText(words); }
            @Override public void heard(String words) { bubble(words, true); callBubble = null; showButtons(null); }
            @Override public void say(String piece) {
                if (callBubble == null) callBubble = bubble(piece, false);
                else callBubble.setText(callBubble.getText() + " " + piece);
            }
            @Override public void reply(JSONObject r) { callReply(r); }
            @Override public void level(float v) { stage.voice(v); }
            @Override public void ended(String why) {
                call = null;
                callBtn.setText("\uD83D\uDCDE");
                callBtn.setContentDescription("Call Karu");
                stage.voice(0);
                setState(State.IDLE, why == null ? "" : why);
            }
        });
        call.start(Actions.mediaState(this));
    }

    /** A call's answer: its buttons and action, as reply() does, but he's said it already. */
    private void callReply(JSONObject r) {
        showButtons(r.optJSONArray("buttons"));
        JSONObject action = r.optJSONObject("action");
        String type = action == null ? "" : action.optString("type");
        if (type.isEmpty()) return;
        if (type.equals("sms")) showSms(action);
        else if (type.equals("alarm") || type.equals("timer") || type.equals("media") || type.equals("play") || type.equals("tab")) act(action);
        else if (afterSpeech(type)) { if (call != null) call.end(); doAfterSpeech(type, action); }   // a phone call, control: the call steps aside
        else unlocked(() -> act(action));
    }

    @Override
    protected void onStop() {   // the microphone only while this screen is up
        if (call != null && !isChangingConfigurations()) call.end();
        super.onStop();
    }

    private boolean onMic(View v, MotionEvent e) {
        if (call != null) return true;   // (on a call there's nothing to press)
        switch (e.getActionMasked()) {
            case MotionEvent.ACTION_DOWN:
                downAt = SystemClock.uptimeMillis();
                pressStarted = false;
                if (state == State.LISTENING) {
                    Recorder r = recorder;
                    if (r != null) r.stop();
                } else if (state != State.THINKING) {
                    startListening(true);
                    pressStarted = recorder != null;
                }
                return true;
            case MotionEvent.ACTION_UP:
            case MotionEvent.ACTION_CANCEL:
                Recorder r = recorder;
                if (pressStarted && r != null) {
                    if (SystemClock.uptimeMillis() - downAt > 450) r.stop();   // held: push-to-talk ends here
                    else { r.release(); setState(State.LISTENING, "Listening…"); }   // a tap: hands-free
                }
                pressStarted = false;
                if (e.getActionMasked() == MotionEvent.ACTION_UP) v.performClick();
                return true;
        }
        return false;
    }

    // ---------------- little view helpers ----------------

    int dp(float v) { return Ui.dp(this, v); }

    /** The round mic beside the message box: gold, red while listening (a ring follows your voice), dim while thinking. */
    static final class MicButton extends View {
        private final Paint fill = new Paint(Paint.ANTI_ALIAS_FLAG), ring = new Paint(Paint.ANTI_ALIAS_FLAG),
                glyph = new Paint(Paint.ANTI_ALIAS_FLAG);
        private State state = State.IDLE;
        private float level, shown;

        MicButton(Context c) {
            super(c);
            ring.setStyle(Paint.Style.STROKE);
            glyph.setTextAlign(Paint.Align.CENTER);
            setContentDescription("Talk to Karu (hold to talk)");
        }

        void setState(State s) { state = s; invalidate(); }

        void setLevel(float v) { level = v; invalidate(); }

        @Override
        protected void onDraw(Canvas c) {
            float cx = getWidth() / 2f, cy = getHeight() / 2f, r = Math.min(cx, cy) * 0.86f;
            shown += (level - shown) * 0.5f;
            if (state == State.LISTENING) {
                ring.setColor(Color.argb(150, 255, 107, 129));
                ring.setStrokeWidth(r * 0.12f);
                c.drawCircle(cx, cy, Math.min(cx, cy) * (0.9f + 0.1f * (float) Math.sqrt(shown)), ring);
                fill.setShader(null);
                fill.setColor(Ui.RED);
            } else if (state == State.THINKING) {
                fill.setShader(null);
                fill.setColor(0x55FFFFFF);
            } else {
                fill.setShader(new android.graphics.LinearGradient(cx - r, cy - r, cx + r, cy + r, Ui.ACCENT, Ui.ACCENT2,
                        android.graphics.Shader.TileMode.CLAMP));
            }
            c.drawCircle(cx, cy, r, fill);
            glyph.setColor(state == State.LISTENING || state == State.THINKING ? Ui.TEXT : Ui.BG);
            glyph.setTextSize(r * 0.8f);
            String g = state == State.LISTENING ? "■" : state == State.THINKING ? "…" : state == State.SPEAKING ? "◼" : "🎙";
            c.drawText(g, cx, cy - (glyph.descent() + glyph.ascent()) / 2, glyph);
            if (Math.abs(level - shown) > 0.01f) postInvalidateOnAnimation();
        }

        @Override
        public boolean performClick() { return super.performClick(); }
    }
}
