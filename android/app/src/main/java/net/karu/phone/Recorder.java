package net.karu.phone;

import android.annotation.SuppressLint;
import android.content.Context;
import android.media.AudioAttributes;
import android.media.AudioFocusRequest;
import android.media.AudioFormat;
import android.media.AudioManager;
import android.media.AudioRecord;
import android.media.MediaRecorder;

import java.io.ByteArrayOutputStream;

/**
 * 16 kHz mono 16-bit PCM, what /phone/talk (Whisper) takes. While held it records until released; otherwise it
 * stops by itself about a second after your voice stops (VoiceDetector), or after 7 s of nothing. Music pauses meanwhile.
 */
final class Recorder {
    interface Level { void on(float v); }

    static final int RATE = 16000;
    private static final int FRAME = 480;          // 30 ms
    private static final int END_SILENCE_MS = 1300;
    private static final int NOTHING_MS = 7000;
    private static final int MAX_MS = 45000;
    // quiet after your voice before Karu takes it you've finished (the voice detector itself is ~0.25 s late, so add that):
    // 0.5 s was too short for someone thinking out loud ("Oh, okay, and..." went off alone). Longer when the
    // words so far (LiveText) end like "and", "um", "...", shorter when they sound finished and cover the end
    static final int VOICE_END_MS = 850, VOICE_END_DONE_MS = 450, VOICE_END_MORE_MS = 2300;
    private static final int MAX_AUTO_MS = 25000;    // not held: whatever it thinks it hears, a limit
    static volatile String lastTurn = "";            // how the last recording went, for the server's log

    static final java.util.concurrent.atomic.AtomicInteger ACTIVE = new java.util.concurrent.atomic.AtomicInteger();   // (WakeService gives way)
    private final Context c;
    private volatile boolean stop, hold;
    private volatile ByteArrayOutputStream out;
    private volatile String words = "";   // the latest words heard so far (LiveText), of the first wordsBytes recorded
    private volatile int wordsBytes;

    /** What LiveText heard of the first `bytes` of this recording. */
    void heard(String w, int bytes) { words = w; wordsBytes = bytes; }

    /** Not over yet: ends like "and", "but", "um", "...", a comma. As phone.py's unfinished(), wake.js's unfinished(). */
    static boolean unfinished(String text) {
        String t = text == null ? "" : text.trim();
        if (t.isEmpty()) return false;
        if (t.endsWith("...") || t.endsWith("\u2026") || t.endsWith(",") || t.endsWith("-")) return true;
        if (t.endsWith("?") || t.endsWith("!")) return false;   // a question is over ("what's the weather like?")
        String[] w = t.toLowerCase(java.util.Locale.ROOT).replaceAll("[^a-z' ]+", " ").trim().split("\\s+");
        return w.length > 0 && UNFINISHED.contains(w[w.length - 1].replace("'", ""));
    }

    private static final java.util.Set<String> UNFINISHED = new java.util.HashSet<>(java.util.Arrays.asList((
            "and but or so because cause um uh er erm hmm like the a an to with of for then if when that which my our your his her "
            + "their is are was were i we you also plus maybe probably just well actually basically about from at in on").split(" ")));

    /** How long a quiet spell ends the turn, from what's been heard of it so far. */
    private long quietEnough(long lastVoiceMs) {
        String w = words;
        boolean fresh = !w.isEmpty() && wordsBytes / 32L >= lastVoiceMs - 250;   // (16 kHz 16-bit: 32 bytes a ms)
        if (!fresh) return VOICE_END_MS;
        if (unfinished(w)) return VOICE_END_MORE_MS;
        return w.matches(".*[.!?]$") ? VOICE_END_DONE_MS : VOICE_END_MS;
    }

    /** hold: a finger is on the button, so no stopping by itself until release() (a tap) or stop() (let go). */
    Recorder(Context c, boolean hold) {
        this.c = c.getApplicationContext();
        this.hold = hold;
        NotifListener.hush();
        ControlService.hush();
    }

    void stop() { stop = true; }

    /** What's been recorded so far, for the words to appear as you talk (LiveText). */
    byte[] soFar() {
        ByteArrayOutputStream o = out;
        return o == null ? null : o.toByteArray();
    }

    void release() { hold = false; }

    /** The phone's music pauses while Karu listens (and comes back after), or he hears the song; returned to give back. */
    static AudioFocusRequest quietMusic(Context c) {
        AudioFocusRequest f = new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_EXCLUSIVE)
                .setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ASSISTANT)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build()).build();
        c.getSystemService(AudioManager.class).requestAudioFocus(f);
        return f;
    }

    static void musicBack(Context c, AudioFocusRequest f) {
        if (f != null) c.getSystemService(AudioManager.class).abandonAudioFocusRequest(f);
    }

    /** Blocks until done. null when it stopped by itself without hearing anything; stop() always returns the audio. */
    @SuppressLint("MissingPermission")
    byte[] record(Level level) {
        int min = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT);
        AudioRecord rec = new AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, RATE,
                AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, Math.max(min, FRAME * 8));
        if (rec.getState() != AudioRecord.STATE_INITIALIZED) { rec.release(); return null; }
        ACTIVE.incrementAndGet();
        AudioFocusRequest quiet = quietMusic(c);
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        this.out = out;
        short[] buf = new short[FRAME];
        byte[] bytes = new byte[FRAME * 2];
        long samples = 0, lastVoiceMs = 0;
        double floor = -1;
        boolean speech = false;
        String end = "stopped";
        rec.startRecording();
        VoiceDetector vad = VoiceDetector.open(c);
        try {
            while (!stop) {
                int n = rec.read(buf, 0, FRAME);
                if (n <= 0) break;
                double sum = 0;
                for (int i = 0; i < n; i++) {
                    sum += buf[i] * (double) buf[i];
                    bytes[2 * i] = (byte) buf[i];
                    bytes[2 * i + 1] = (byte) (buf[i] >> 8);
                }
                out.write(bytes, 0, n * 2);
                samples += n;
                long ms = samples * 1000 / RATE;
                double rms = Math.sqrt(sum / n);
                boolean voice;
                if (vad != null) {
                    voice = vad.push(buf, n);
                } else {
                    if (ms < 300) floor = floor < 0 ? rms : (floor * 0.8 + rms * 0.2);   // the room, before you start
                    // capped, so talking straight away (a loud "floor") still counts as speech
                    voice = rms > Math.max(450, Math.min(floor * 2.5, 2500));
                }
                if (voice) { speech = true; lastVoiceMs = ms; }
                level.on((float) Math.min(1, rms / 5000));
                if (!hold) {
                    if (speech && ms - lastVoiceMs > (vad != null ? quietEnough(lastVoiceMs) : END_SILENCE_MS)) { end = "silence"; break; }
                    if (!speech && ms > NOTHING_MS) { end = "nothing"; break; }
                    if (ms > MAX_AUTO_MS) { end = "limit"; break; }
                }
                if (ms > MAX_MS) { end = "limit"; break; }
            }
            lastTurn = "rec=" + samples * 1000 / RATE + "ms end=" + end + " vad=" + (vad != null ? 1 : 0);
        } finally {
            ACTIVE.decrementAndGet();
            rec.stop();
            rec.release();
            if (vad != null) vad.close();
            musicBack(c, quiet);
            level.on(0);
        }
        return speech || stop ? out.toByteArray() : null;
    }
}
