package net.karu.phone;

import android.annotation.SuppressLint;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.pm.ServiceInfo;
import android.media.AudioFormat;
import android.media.AudioManager;
import android.media.AudioRecord;
import android.media.MediaRecorder;
import android.media.ToneGenerator;
import android.os.BatteryManager;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.PowerManager;
import android.os.VibrationEffect;
import android.os.Vibrator;

import com.k2fsa.sherpa.onnx.KeywordSpotter;
import com.k2fsa.sherpa.onnx.KeywordSpotterConfig;
import com.k2fsa.sherpa.onnx.LibraryLoader;
import com.k2fsa.sherpa.onnx.OnlineModelConfig;
import com.k2fsa.sherpa.onnx.OnlineStream;
import com.k2fsa.sherpa.onnx.OnlineTransducerModelConfig;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.util.concurrent.atomic.AtomicReference;

/**
 * "Hey Karu" with the phone anywhere: the microphone stays open and sherpa-onnx listens on the phone itself, running only
 * when there's a voice. Anything close goes to Whisper to be sure (confirm()): the phone's own if it has the model
 * (LocalSpeech), then nothing leaves it; else the home server's. Then the tone, the rest of the sentence on the same recording (no words lost), and TalkActivity takes that audio as if the mic button had. Off
 * unless switched on in Settings. Android only lets a microphone service start with the app on screen, so it comes
 * back after a restart when Karu is next opened (BootReceiver posts a reminder).
 */
public class WakeService extends Service {
    private static final String CH = "wake", MODEL = "kws", STOP = "stop";
    private static final int NOTE = 5, RATE = 16000, CHUNK = 1600;   // 100 ms
    private static final int LOUD = 90;                  // about -50 dBFS: anything quieter isn't worth the engine waking for
    private static final long QUIET_MS = 1500;
    private static final int PREROLL = 6;
    private static final int END_SILENCE_MS = 1300, NOTHING_MS = 5000, MAX_MS = 30000;
    private static final float[] SENSITIVITY = {0.15f, 0.08f, 0.04f};   // low, normal, high: the engine's keyword threshold
    static final String[] SENSITIVITY_NAMES = {"Low", "Normal", "High"};
    private static final long REPORT_MS = 60_000, MUTED_MS = 4000;
    private static final long CLIP_AFTER_MS = 600, CHECK_WAIT_MS = 10_000, TONE_MS = 400;   // sent with a little more than the phrase; the tone isn't speech
    private static final int MAX_CHECKS_PER_MIN = 20;
    private static volatile byte[] heard;
    private static volatile String state = "Off";
    private static volatile int level, hits, testHits;
    static volatile boolean capturing;      // the sentence after "Hey Karu" is being recorded
    static volatile String partial = "";    // what it says so far (TalkActivity shows it)

    private final Handler main = new Handler(Looper.getMainLooper());
    private volatile boolean running;
    private Thread loop;
    private AudioRecord rec;
    private VoiceDetector vad;
    private double peak;   // loudest moment since the last report
    private int fed;       // chunks that went through the engine since then
    private final short[] ring = new short[RATE * 5 / 2];
    private int ringAt;
    private static volatile int checks, rejects, fails, dropped;
    private final java.util.ArrayDeque<Long> recent = new java.util.ArrayDeque<>();
    private String word = "";            // the spelling that set off this check
    private String lastWord = "";        // which spelling of "Karu" matched (keywords.txt), to tune them
    private String lastStage = "";       // where the last run had got to when it ended
    private boolean engineProven;        // audio has been all the way through it in this run

    /** The switch, or "turn on Hey Karu": a fresh start for the count of crashes too. */
    static void turn(Context c, boolean on) {
        Karu.prefs(c).edit().putBoolean("wake", on).putInt("wake_deaths", 0).apply();
        sync(c);
    }

    /** App.whyDied: it was switched off because the engine kept taking Karu down. */
    static void stoppedItself() {
        state = "Stopped: the engine crashed twice on this phone, so it switched itself off";
    }

    /** How far the engine got, written straight away: if the whole app dies, the next run can say where. */
    private void stage(String s) {
        Karu.prefs(this).edit().putString("wake_stage", s).commit();
    }

    /** For Settings: what it's doing now, how loud the microphone is, what it's heard. */
    static String statusLine() {
        StringBuilder b = new StringBuilder(state);
        if (state.equals("Listening")) {
            int bars = (int) Math.min(12, Math.max(0, Math.round(Math.log10(Math.max(1, level)) * 3.2)));
            b.append("   ").append("▮".repeat(bars)).append("▯".repeat(12 - bars));
        }
        b.append("\nHeard “Hey Karu” ").append(hits).append(" times, near misses dropped ").append(rejects);
        if (fails > 0) b.append(", couldn't reach the server ").append(fails);
        return b.append("\nTest phrase “hello world” ").append(testHits).append(" times").toString();
    }

    /** Switched on? Start it (only works with Karu on screen); switched off? Stop it. */
    static void sync(Context c) {
        boolean want = Karu.prefs(c).getBoolean("wake", false);
        boolean on = want && c.checkSelfPermission(android.Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED;
        if (want && !on) state = "Karu isn't allowed to use the microphone";
        try {
            if (on) c.startForegroundService(new Intent(c, WakeService.class));
            else c.stopService(new Intent(c, WakeService.class));
        } catch (RuntimeException e) {   // not allowed from the background: the next time Karu is opened
            if (on) {
                state = "Couldn't start: " + e.getMessage();
                App.report(c, e);
            }
        }
        if (!want) state = "Off";
    }

    static void restart(Context c) {
        c.stopService(new Intent(c, WakeService.class));
        sync(c);
    }

    /** After a restart or an update it can't start by itself: a nudge, if it was on. */
    static void remind(Context c) {
        if (!Karu.prefs(c).getBoolean("wake", false)) return;
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        nm.createNotificationChannel(new NotificationChannel(CH, "Listening for Hey Karu", NotificationManager.IMPORTANCE_LOW));
        try {
            nm.notify(NOTE + 3, new Notification.Builder(c, CH).setSmallIcon(R.drawable.ic_mic).setContentTitle("“Hey Karu” is waiting")
                    .setContentText("Open Karu once to start listening again").setAutoCancel(true)
                    .setContentIntent(PendingIntent.getActivity(c, 3, new Intent(c, TalkActivity.class), PendingIntent.FLAG_IMMUTABLE)).build());
        } catch (SecurityException ignored) {
        }
    }

    /** What was said after "Hey Karu", once (TalkActivity). */
    static byte[] take() {
        byte[] b = heard;
        heard = null;
        return b;
    }

    @Override
    public void onCreate() {
        super.onCreate();
        getSystemService(NotificationManager.class).createNotificationChannel(new NotificationChannel(CH, "Listening for Hey Karu", NotificationManager.IMPORTANCE_LOW));
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent != null && STOP.equals(intent.getAction())) {
            Karu.prefs(this).edit().putBoolean("wake", false).apply();
            stopSelf();
            return START_NOT_STICKY;
        }
        if (!foreground(ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE)) {   // Android said no: leave properly
            set("Android refused the microphone. Open Karu and try again");
            foreground(ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
            stopSelf();
            return START_NOT_STICKY;
        }
        if (loop == null || !loop.isAlive()) {
            running = true;
            set("Starting…");
            loop = new Thread(this::listen, "karu-wake");
            loop.start();
        }
        return START_NOT_STICKY;
    }

    private boolean foreground(int type) {
        try {
            startForeground(NOTE, note(), type);
            return true;
        } catch (RuntimeException e) {
            return false;
        }
    }

    private Notification note() {
        Intent stop = new Intent(this, WakeService.class).setAction(STOP);
        return new Notification.Builder(this, CH).setSmallIcon(R.drawable.ic_mic).setContentTitle("Listening for “Hey Karu”")
                .setContentText(state.equals("Listening") || state.equals("Off") ? "Listening on this phone" : state).setOngoing(true)
                .setContentIntent(PendingIntent.getActivity(this, 0, new Intent(this, TalkActivity.class), PendingIntent.FLAG_IMMUTABLE))
                .addAction(new Notification.Action.Builder(null, "Turn off", PendingIntent.getService(this, 1, stop, PendingIntent.FLAG_IMMUTABLE)).build())
                .build();
    }

    @Override
    public void onDestroy() {
        running = false;
        if (loop != null) loop.interrupt();
        if (!state.startsWith("Couldn't start") && !state.startsWith("Android refused")) set("Off");
        level = 0;
        super.onDestroy();
    }

    private void set(String s) {
        if (s.equals(state)) return;
        state = s;
        if (running && !s.equals("Off")) {
            try { getSystemService(NotificationManager.class).notify(NOTE, note()); } catch (RuntimeException ignored) {}
        }
        report(false);
    }

    /** What it's doing, for the server's log (data/wake_status.log): no sound and no words. */
    private void report(boolean periodic) {
        String body;
        try {
            body = new JSONObject().put("version", BuildConfig.VERSION_NAME).put("state", state).put("peak", (int) peak).put("fed", fed)
                    .put("hits", hits).put("test_hits", testHits).put("periodic", periodic).put("last_run_stage", lastStage)
                    .put("word", lastWord).put("sensitivity", Karu.prefs(this).getInt("wake_sensitivity", 1))
                    .put("checks", checks).put("rejects", rejects).put("fails", fails).put("dropped", dropped).toString();
        } catch (org.json.JSONException e) {
            return;
        }
        peak = 0;
        fed = 0;
        new Thread(() -> {
            try {
                Karu.request(this, "POST", "/phone/wake-status", "application/json", body.getBytes(java.nio.charset.StandardCharsets.UTF_8), 15000);
            } catch (Exception ignored) {
            }
        }, "karu-wake-report").start();
    }

    @Override
    public IBinder onBind(Intent i) { return null; }

    // ---------------- listening ----------------

    private void listen() {
        KeywordSpotter spotter;
        OnlineStream stream;
        String before = Karu.prefs(this).getString("wake_stage", "");
        try {
            stage("loading");
            spotter = spotter();
            stream = spotter.createStream();
            stage("idle");
            lastStage = before;
            report(false);
        } catch (Throwable t) {   // the engine is native code on a phone it was never tried on: an error here mustn't end Karu
            App.report(this, t);
            set("Couldn't start: " + t);
            Karu.prefs(this).edit().putBoolean("wake", false).apply();
            main.post(() -> {
                getSystemService(NotificationManager.class).notify(NOTE + 1, new Notification.Builder(this, CH).setSmallIcon(R.drawable.ic_mic)
                        .setContentTitle("“Hey Karu” couldn't start").setContentText("It's been switched off; the error went to Karu's log.").build());
                stopSelf();
            });
            return;
        }
        vad = VoiceDetector.open(this);
        short[] buf = new short[CHUNK];
        float[][] preroll = new float[PREROLL][];
        int slot = 0;
        boolean feeding = false;
        long loudAt = 0, reportAt = System.currentTimeMillis(), soundAt = reportAt;
        try {
            while (running) {
                long tick = System.currentTimeMillis();
                if (tick - reportAt > REPORT_MS) { report(true); reportAt = tick; }
                String paused = pausedBecause();
                if (paused != null) {
                    set(paused);
                    level = 0;
                    closeMic();
                    if (feeding) { spotter.reset(stream); feeding = false; }
                    Thread.sleep(paused.startsWith("Paused while Karu") ? 200 : 1000);
                    soundAt = System.currentTimeMillis();
                    continue;
                }
                if (rec == null && !openMic()) { set("Can't open the microphone"); Thread.sleep(2000); continue; }
                int n = rec.read(buf, 0, CHUNK);
                if (n <= 0) { set("The microphone stopped working (" + n + ")"); closeMic(); Thread.sleep(500); continue; }
                float[] f = new float[n];
                double sum = 0;
                for (int i = 0; i < n; i++) { f[i] = buf[i] / 32768f; sum += buf[i] * (double) buf[i]; }
                long now = System.currentTimeMillis();
                double rms = Math.sqrt(sum / n);
                level = (int) rms;
                peak = Math.max(peak, rms);
                // pure digital silence isn't a quiet room: it's Android muting the app
                if (rms > 0) soundAt = now;
                set(now - soundAt > MUTED_MS ? "Android is muting the microphone" : "Listening");
                // quiet: nothing needs to run at all. Loud: the small voice model says if it's a voice, so road noise doesn't keep the engine going
                boolean voice = rms > LOUD && (vad == null || vad.push(buf, n));
                if (voice) {
                    if (!feeding) {
                        for (int i = 0; i < PREROLL; i++) {
                            float[] p = preroll[(slot + i) % PREROLL];
                            if (p != null) stream.acceptWaveform(p, RATE);
                        }
                        feeding = true;
                    }
                    loudAt = now;
                }
                for (int i = 0; i < n; i++) { ring[ringAt] = buf[i]; ringAt = (ringAt + 1) % ring.length; }
                preroll[slot] = f;
                slot = (slot + 1) % PREROLL;
                if (!feeding) continue;
                fed++;
                if (!engineProven) stage("accept");
                stream.acceptWaveform(f, RATE);
                String word = "";
                while (spotter.isReady(stream)) {
                    if (!engineProven) stage("decode");
                    spotter.decode(stream);
                    if (!engineProven) stage("result");
                    String w = spotter.getResult(stream).getKeyword();
                    if (!w.isEmpty()) word = w;
                    if (!engineProven) {
                        engineProven = true;
                        stage("ok");
                        Karu.prefs(this).edit().putInt("wake_deaths", 0).apply();
                        report(false);
                    }
                }
                if (word.equals("HELLO_WORLD")) {   // the engine's own example phrase: tells a deaf engine from a word it can't catch
                    testHits++;
                    spotter.reset(stream);
                    feeding = false;
                    report(false);
                } else if (!word.isEmpty()) {
                    this.word = word;
                    spotter.reset(stream);
                    feeding = false;
                    confirm(ringBytes());
                    reportAt = soundAt = System.currentTimeMillis();
                } else if (now - loudAt > QUIET_MS) {
                    spotter.reset(stream);
                    feeding = false;
                }
            }
        } catch (InterruptedException ignored) {
            // switched off
        } catch (RuntimeException e) {
            App.report(this, e);
        } finally {
            closeMic();
            stream.release();
            spotter.release();
            if (vad != null) vad.close();
        }
    }

    /** Why not now, or null: not during a call, or Karu's own listening, or (if asked) away from power and headphones; not on a low battery. */
    private String pausedBecause() {
        if (Recorder.ACTIVE.get() > 0) return "Paused while Karu is recording";
        AudioManager am = getSystemService(AudioManager.class);
        int mode = am.getMode();
        if (mode == AudioManager.MODE_IN_CALL || mode == AudioManager.MODE_IN_COMMUNICATION || mode == AudioManager.MODE_RINGTONE) return "Paused during a call";
        BatteryManager bm = getSystemService(BatteryManager.class);
        if (bm.isCharging()) return null;
        if (getSystemService(PowerManager.class).isPowerSaveMode()) return "Paused: battery saver is on";
        if (bm.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY) < 15) return "Paused: battery under 15%";
        if (Karu.prefs(this).getBoolean("wake_power_only", false) && !Announcer.headphones(am)) return "Paused: only while charging or with headphones";
        return null;
    }

    @SuppressLint("MissingPermission")
    private boolean openMic() {
        int min = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT);
        AudioRecord r = new AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, RATE, AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT, Math.max(min, CHUNK * 4));
        if (r.getState() != AudioRecord.STATE_INITIALIZED) { r.release(); return false; }
        r.startRecording();
        rec = r;
        return true;
    }

    /** The last 2.5 s, oldest first: "Hey Karu" itself, which has just been said. */
    private byte[] ringBytes() {
        byte[] b = new byte[ring.length * 2];
        for (int i = 0; i < ring.length; i++) {
            short v = ring[(ringAt + i) % ring.length];
            b[2 * i] = (byte) v;
            b[2 * i + 1] = (byte) (v >> 8);
        }
        return b;
    }

    private void closeMic() {
        AudioRecord r = rec;
        rec = null;
        if (r != null) {
            try { r.stop(); } catch (IllegalStateException ignored) {}
            r.release();
        }
    }

    /**
     * The engine's only a first ear, and a loose one (it doesn't know every accent): Whisper on the home server has the
     * last word on the moment just heard. All the while the recording goes on, so if it was "Hey Karu", nothing said
     * after it is lost. Only then the tone, Karu's screen and the rest of the sentence; if not, this is forgotten.
     */
    private void confirm(byte[] before) {
        long now = System.currentTimeMillis();
        while (!recent.isEmpty() && now - recent.peekFirst() > 60_000) recent.removeFirst();
        if (recent.size() >= MAX_CHECKS_PER_MIN) { dropped++; return; }   // music, a TV: not the server's whole minute
        recent.addLast(now);
        checks++;
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        out.write(before, 0, before.length);
        short[] buf = new short[480];
        byte[] bytes = new byte[960];
        AtomicReference<JSONObject> verdict = new AtomicReference<>();
        Thread live = null, asked = null;
        ToneGenerator tone = null;
        android.media.AudioFocusRequest quiet = null;
        long samples = 0, lastVoice = 0, yesAt = -1;
        boolean more = false;
        try {
            while (running) {
                int n = rec == null ? -1 : rec.read(buf, 0, buf.length);
                if (n <= 0) return;
                double sum = 0;
                for (int i = 0; i < n; i++) {
                    sum += buf[i] * (double) buf[i];
                    bytes[2 * i] = (byte) buf[i];
                    bytes[2 * i + 1] = (byte) (buf[i] >> 8);
                }
                out.write(bytes, 0, n * 2);
                samples += n;
                long ms = samples * 1000 / RATE;
                boolean voice = vad != null ? vad.push(buf, n) : Math.sqrt(sum / n) > 450;
                if (voice) lastVoice = ms;
                if (asked == null && ms >= CLIP_AFTER_MS) asked = ask(out.toByteArray(), verdict);
                if (yesAt < 0) {
                    JSONObject v = verdict.get();
                    if (v == null) {
                        if (ms > CHECK_WAIT_MS) { fails++; return; }
                        continue;
                    }
                    if (!v.has("wake")) { fails++; return; }
                    if (!v.optBoolean("wake")) { rejects++; return; }
                    hits++;
                    lastWord = word;
                    yesAt = ms;
                    more = !v.optString("rest").isEmpty();
                    quiet = Recorder.quietMusic(this);
                    tone = heard();
                    live = LiveText.start(this, out::toByteArray, words -> partial = words);
                    continue;
                }
                if (voice && ms > yesAt + TONE_MS) more = true;
                if (more && ms - lastVoice > (vad != null ? Recorder.VOICE_END_MS : END_SILENCE_MS)) break;
                if (!more && ms - yesAt > NOTHING_MS) break;
                if (ms > MAX_MS) break;
            }
            if (yesAt >= 0) said(more ? out.toByteArray() : null);
        } finally {
            if (yesAt >= 0) capturing = false;
            if (live != null) live.interrupt();
            if (tone != null) tone.release();
            Recorder.musicBack(this, quiet);
            report(false);
        }
    }

    private Thread ask(byte[] pcm, AtomicReference<JSONObject> verdict) {
        Thread t = new Thread(() -> {
            JSONObject r = new JSONObject();
            try {
                String words = Karu.prefs(this).getString("lang", "en").equals("en") ? LocalSpeech.hear(this, pcm) : null;
                if (words != null) {   // nothing has left the phone
                    String rest = WakeWords.rest(words);
                    verdict.set(new JSONObject().put("wake", rest != null).put("rest", rest == null ? "" : rest));
                    return;
                }
                r = Karu.parse(Karu.request(this, "POST", "/phone/wake-check?language=" + Karu.prefs(this).getString("lang", "en"),
                        "application/octet-stream", pcm, (int) CHECK_WAIT_MS));
            } catch (Exception ignored) {   // no server, no waking: stays quiet (no "wake" in the answer)
            }
            verdict.set(r);
        }, "karu-wake-check");
        t.start();
        return t;
    }

    /** It was him: the tone, a buzz, and Karu's screen now, so the words can appear as they're said. */
    private ToneGenerator heard() {
        ToneGenerator tone = null;
        try {
            tone = new ToneGenerator(AudioManager.STREAM_MUSIC, 70);
            tone.startTone(ToneGenerator.TONE_PROP_ACK, 150);
        } catch (RuntimeException ignored) {
        }
        Vibrator v = getSystemService(Vibrator.class);
        if (v != null) v.vibrate(VibrationEffect.createOneShot(60, VibrationEffect.DEFAULT_AMPLITUDE));
        NotifListener.hush();
        ControlService.hush();
        partial = "";
        capturing = true;
        try {
            startActivity(new Intent(this, TalkActivity.class).setAction(TalkActivity.ACTION_WAKE).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        } catch (RuntimeException ignored) {
        }
        return tone;
    }

    private void said(byte[] pcm) {
        heard = pcm;
        Recorder.lastTurn = "wake rec=" + (pcm == null ? 0 : pcm.length / 32) + "ms vad=" + (vad != null ? 1 : 0);
        if (pcm == null) return;   // "Hey Karu" and then nothing
        Intent go = new Intent(this, TalkActivity.class).setAction(TalkActivity.ACTION_WAKE).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        // Android can quietly refuse to bring a screen up from here: then a tap does
        main.postDelayed(() -> {
            if (heard == pcm) getSystemService(NotificationManager.class).notify(NOTE + 2, new Notification.Builder(this, CH).setSmallIcon(R.drawable.ic_mic)
                    .setContentTitle("Tap to send that to Karu").setAutoCancel(true)
                    .setContentIntent(PendingIntent.getActivity(this, 2, go, PendingIntent.FLAG_IMMUTABLE)).build());
        }, 2500);
    }

    // ---------------- the engine ----------------

    private KeywordSpotter spotter() throws IOException {
        LibraryLoader.setAutoLoadEnabled(false);
        System.loadLibrary("sherpa-onnx-jni");
        File dir = new File(getFilesDir(), MODEL);
        String[] names = {"encoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx", "decoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx",
                "joiner-epoch-12-avg-2-chunk-16-left-64.int8.onnx", "tokens.txt", "keywords.txt"};
        if (Karu.prefs(this).getInt("wake_model", 0) != BuildConfig.VERSION_CODE || !new File(dir, names[0]).exists()) {
            dir.mkdirs();
            for (String n : names) {
                try (InputStream in = getAssets().open(MODEL + "/" + n); FileOutputStream o = new FileOutputStream(new File(dir, n))) {
                    byte[] b = new byte[65536];
                    for (int r; (r = in.read(b)) > 0; ) o.write(b, 0, r);
                }
            }
            Karu.prefs(this).edit().putInt("wake_model", BuildConfig.VERSION_CODE).apply();
        }
        String p = dir.getPath() + "/";
        OnlineTransducerModelConfig tr = OnlineTransducerModelConfig.builder().setEncoder(p + names[0]).setDecoder(p + names[1]).setJoiner(p + names[2]).build();
        OnlineModelConfig model = OnlineModelConfig.builder().setTransducer(tr).setTokens(p + names[3]).setNumThreads(1).setDebug(false).setProvider("cpu").setModelType("zipformer2").build();
        int s = Math.max(0, Math.min(2, Karu.prefs(this).getInt("wake_sensitivity", 1)));
        return new KeywordSpotter(KeywordSpotterConfig.builder().setOnlineModelConfig(model).setKeywordsFile(p + names[4])
                .setKeywordsScore(1.5f).setKeywordsThreshold(SENSITIVITY[s]).setMaxActivePaths(4).setNumTrailingBlanks(2).build());
    }
}
