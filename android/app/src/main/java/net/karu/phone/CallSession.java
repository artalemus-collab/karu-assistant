package net.karu.phone;

import android.annotation.SuppressLint;
import android.content.Context;
import android.media.AudioAttributes;
import android.media.AudioDeviceInfo;
import android.media.AudioFocusRequest;
import android.media.AudioFormat;
import android.media.AudioManager;
import android.media.AudioRecord;
import android.media.AudioTrack;
import android.media.MediaRecorder;
import android.media.audiofx.AcousticEchoCanceler;
import android.media.audiofx.NoiseSuppressor;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;

import org.json.JSONException;
import org.json.JSONObject;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.LinkedBlockingQueue;

/**
 * Call mode: one open line to Karu (the server's /call, call.py), like a phone call. The microphone streams the whole
 * time, in Android's call mode so its echo canceller takes Karu's own voice out of it; the voice detector (Silero) says
 * when someone speaks; the server says when the turn is over, answers, and streams Karu's voice back, played here as it
 * comes. Between turns the line is just quiet. Ends on "bye", end(), or a minute of nobody talking.
 * Events arrive on the main thread.
 */
final class CallSession {
    interface Events {
        void state(String s);        // connecting | listening | thinking | speaking
        void partial(String words);  // what you're saying, so far
        void heard(String words);    // your turn, as Karu took it
        void say(String piece);      // what he's saying
        void reply(JSONObject r);    // the whole answer, for its action and buttons (/phone/talk's shape)
        void level(float v);         // how loud his voice is now, for his mouth
        void ended(String why);
    }

    private static final int RATE = 16000, FRAME = 480;   // 30 ms
    private final Context c;
    private final Events ev;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final LinkedBlockingQueue<byte[]> voice = new LinkedBlockingQueue<>();
    // what's sent from the main thread (taps, voice control, hanging up) goes out from here: Android won't let the
    // main thread write to the network (it threw on every hang-up, and taps on Karu were silently lost)
    private final ExecutorService out = Executors.newSingleThreadExecutor();
    private volatile WebSocket ws;
    private volatile boolean running = true, playing, ducked, voiceOn;   // ducked: someone's talking over him (until the server says)
    private volatile int outRate = 22050, flushes;
    private volatile String endedWhy;
    private AudioFocusRequest focus;
    private int oldMode = AudioManager.MODE_NORMAL;

    CallSession(Context c, Events ev) {
        this.c = c.getApplicationContext();
        this.ev = ev;
    }

    void start(String media) {
        ui(() -> ev.state("connecting"));
        new Thread(() -> {
            try {
                WebSocket w = new WebSocket(Karu.url(c), "/call", 10000);
                ws = w;
                w.sendText(new JSONObject().put("type", "start").put("token", Karu.prefs(c).getString("token", ""))
                        .put("client", "phone").put("lang", Karu.prefs(c).getString("lang", "en")).put("media", media).toString());
                callAudio(true);
                new Thread(this::mic, "karu-call-mic").start();
                new Thread(this::player, "karu-call-voice").start();
                w.read(new WebSocket.Listener() {
                    @Override public void text(String s) { message(s); }
                    @Override public void binary(byte[] b) { voice.offer(b); }
                });
                finish(endedWhy != null ? endedWhy : "The line closed");
            } catch (Exception e) {
                finish(running ? "Couldn't reach Karu: " + (e.getMessage() != null ? e.getMessage() : "no connection") : null);
            }
        }, "karu-call").start();
    }

    /** Hang up. */
    void end() {
        WebSocket w = ws;
        if (w != null) later(() -> {
            try { w.sendText("{\"type\":\"end\"}"); } catch (Exception ignored) {}
            w.close();
        });
        finish(null);
    }

    /** A tap on Karu while he talks: he stops. */
    void stopTalking() {
        drop();
        send("{\"type\":\"stop\"}");
    }

    /** Words of the phone's own (voice control's), said in his voice on this line at the next pause. */
    void say(String text) {
        try { send(new JSONObject().put("type", "say").put("text", text).toString()); } catch (JSONException ignored) {}
    }

    /** Voice control is working: the line isn't quiet, don't hang up. */
    void busy() { send("{\"type\":\"busy\"}"); }

    private void send(String s) {
        WebSocket w = ws;
        if (w == null) return;
        later(() -> { try { w.sendText(s); } catch (Exception ignored) {} });
    }

    private void later(Runnable r) {
        try { out.execute(r); } catch (java.util.concurrent.RejectedExecutionException ignored) {}
    }

    private void message(String s) {
        try {
            JSONObject d = new JSONObject(s);
            switch (d.optString("type")) {
                case "state": String st = d.optString("state"); ui(() -> ev.state(st)); break;
                case "partial": String p = d.optString("text"); ui(() -> ev.partial(p)); break;
                case "heard": String h = d.optString("text"); ui(() -> ev.heard(h)); break;
                case "say": String y = d.optString("text"); ui(() -> ev.say(y)); break;
                case "reply": ui(() -> ev.reply(d)); break;
                case "audio": outRate = d.optInt("rate", 22050); break;
                case "flush": drop(); break;
                case "bye":
                    endedWhy = d.optString("why").equals("quiet") ? "Call ended: nobody said anything for a while" : "Call ended";
                    // after his goodbye has been said
                    new Thread(() -> { waitPlayed(8000); WebSocket w = ws; if (w != null) w.close(); }).start();
                    break;
            }
        } catch (JSONException ignored) {
        }
    }

    private void drop() {
        voice.clear();
        flushes++;
    }

    private void waitPlayed(long maxMs) {
        long until = System.currentTimeMillis() + maxMs;
        try { while ((playing || !voice.isEmpty()) && System.currentTimeMillis() < until) Thread.sleep(100); } catch (InterruptedException ignored) {}
    }

    // ---------------- the microphone ----------------
    @SuppressLint("MissingPermission")
    private void mic() {
        int min = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT);
        AudioRecord rec = new AudioRecord(MediaRecorder.AudioSource.VOICE_COMMUNICATION, RATE, AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT, Math.max(min, FRAME * 8));
        if (rec.getState() != AudioRecord.STATE_INITIALIZED) { rec.release(); end(); return; }
        AcousticEchoCanceler aec = AcousticEchoCanceler.isAvailable() ? AcousticEchoCanceler.create(rec.getAudioSessionId()) : null;
        NoiseSuppressor ns = NoiseSuppressor.isAvailable() ? NoiseSuppressor.create(rec.getAudioSessionId()) : null;
        if (aec != null) aec.setEnabled(true);
        if (ns != null) ns.setEnabled(true);
        Recorder.ACTIVE.incrementAndGet();   // (WakeService gives way)
        VoiceDetector vad = VoiceDetector.open(c);
        short[] buf = new short[FRAME];
        byte[] bytes = new byte[FRAME * 2];
        boolean on = false;
        double floor = -1;
        long n0 = 0;
        rec.startRecording();
        try {
            while (running) {
                int n = rec.read(buf, 0, FRAME);
                if (n <= 0) break;
                double sum = 0;
                for (int i = 0; i < n; i++) {
                    sum += buf[i] * (double) buf[i];
                    bytes[2 * i] = (byte) buf[i];
                    bytes[2 * i + 1] = (byte) (buf[i] >> 8);
                }
                WebSocket w = ws;
                if (w == null) break;
                w.sendBinary(bytes, 0, n * 2);
                boolean voice;
                if (vad != null) voice = vad.push(buf, n);
                else {   // no detector: loudness over the room's
                    double rms = Math.sqrt(sum / n);
                    if (n0++ < 10) floor = floor < 0 ? rms : floor * 0.8 + rms * 0.2;
                    voice = rms > Math.max(450, Math.min(floor * 2.5, 2500));
                }
                if (voice != on) {
                    on = voice;
                    voiceOn = on;
                    ducked = on && playing;   // a voice over his: quieter at once, the server decides if he stops
                    music();
                    w.sendText("{\"type\":\"vad\",\"on\":" + on + "}");
                    // what the phone is playing now (YouTube started mid-call, say), so "pause" and "next" go there
                    if (on) later(() -> { try { w.sendText(new JSONObject().put("type", "media").put("media", Actions.mediaState(c)).toString()); } catch (Exception ignored) {} });
                }
            }
        } catch (Exception ignored) {
        } finally {
            Recorder.ACTIVE.decrementAndGet();
            rec.stop();
            rec.release();
            if (aec != null) aec.release();
            if (ns != null) ns.release();
            if (vad != null) vad.close();
        }
    }

    // ---------------- Karu's voice ----------------
    private AudioTrack track(int rate) {
        int min = AudioTrack.getMinBufferSize(rate, AudioFormat.CHANNEL_OUT_MONO, AudioFormat.ENCODING_PCM_16BIT);
        return new AudioTrack.Builder()
                .setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
                .setAudioFormat(new AudioFormat.Builder().setEncoding(AudioFormat.ENCODING_PCM_16BIT).setSampleRate(rate)
                        .setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build())
                .setTransferMode(AudioTrack.MODE_STREAM).setBufferSizeInBytes(Math.max(min, rate / 5 * 2)).build();
    }

    private void player() {
        AudioTrack t = null;
        int rate = 0, flushed = flushes;
        long written = 0;
        try {
            while (running) {
                byte[] b = voice.poll(100, java.util.concurrent.TimeUnit.MILLISECONDS);
                if (t != null && (flushed != flushes)) {   // he stopped: what's still in the speaker goes too
                    t.pause(); t.flush(); t.release(); t = null; written = 0; flushed = flushes;
                    if (b == null) { playedNow(); continue; }
                }
                if (b == null) {
                    if (t != null && playing && t.getPlaybackHeadPosition() >= written) playedNow();
                    continue;
                }
                if (t == null || rate != outRate) {
                    if (t != null) { t.stop(); t.release(); }
                    rate = outRate; t = track(rate); t.play(); written = 0;
                }
                if (!playing) { playing = true; music(); }
                t.setVolume(ducked ? 0.3f : 1f);
                double sum = 0;
                for (int i = 0; i + 1 < b.length; i += 2) { int v = (short) ((b[i] & 0xFF) | b[i + 1] << 8); sum += (double) v * v; }
                float lv = (float) Math.min(1, Math.sqrt(sum / Math.max(1, b.length / 2)) / 6000);
                ui(() -> ev.level(lv));
                t.write(b, 0, b.length);   // (blocks while the speaker's buffer is full: real time)
                written += b.length / 2;
            }
        } catch (InterruptedException ignored) {
        } finally {
            if (t != null) { t.stop(); t.release(); }
        }
    }

    /** The phone's music under the call: quiet, quieter still while someone speaks or Karu talks (the mic must hear you). */
    private void music() {
        PlayerService.inCall(voiceOn || playing ? 0.12f : 0.35f);
    }

    private void playedNow() {
        if (!playing) return;
        playing = false;
        music();
        ui(() -> ev.level(0));
        send("{\"type\":\"played\"}");
    }

    // ---------------- the phone's audio, as in a call ----------------
    private void callAudio(boolean on) {
        AudioManager am = c.getSystemService(AudioManager.class);
        if (on) {
            // the phone's music lowers, not pauses: music asked for in the call plays along (PlayerService.inCall)
            focus = new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK)
                    .setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION).build()).build();
            am.requestAudioFocus(focus);
            oldMode = am.getMode();
            am.setMode(AudioManager.MODE_IN_COMMUNICATION);   // (so the echo canceller hears what Karu says)
            speaker(am, true);
            music();
        } else {
            PlayerService.inCall(-1);
            speaker(am, false);
            am.setMode(oldMode);
            if (focus != null) am.abandonAudioFocusRequest(focus);
        }
    }

    /** The loudspeaker, not the earpiece: unless headphones or a Bluetooth headset are there, which call mode uses. */
    @SuppressWarnings("deprecation")
    private static void speaker(AudioManager am, boolean on) {
        if (Build.VERSION.SDK_INT >= 31) {
            if (!on) { am.clearCommunicationDevice(); return; }
            AudioDeviceInfo pick = null;
            for (AudioDeviceInfo d : am.getAvailableCommunicationDevices()) {
                int t = d.getType();
                if (t == AudioDeviceInfo.TYPE_BLUETOOTH_SCO || t == AudioDeviceInfo.TYPE_WIRED_HEADSET || t == AudioDeviceInfo.TYPE_USB_HEADSET
                        || (Build.VERSION.SDK_INT >= 31 && t == AudioDeviceInfo.TYPE_BLE_HEADSET)) { pick = d; break; }
                if (t == AudioDeviceInfo.TYPE_BUILTIN_SPEAKER && pick == null) pick = d;
            }
            if (pick != null) am.setCommunicationDevice(pick);
        } else {
            am.setSpeakerphoneOn(on && !am.isWiredHeadsetOn() && !am.isBluetoothScoOn());
        }
    }

    private synchronized void finish(String why) {
        if (!running) return;
        running = false;
        voice.clear();
        try { callAudio(false); } catch (RuntimeException ignored) {}
        WebSocket w = ws;
        if (w != null) later(w::close);
        out.shutdown();
        String y = why;
        ui(() -> ev.ended(y));
    }

    private void ui(Runnable r) { main.post(r); }
}
