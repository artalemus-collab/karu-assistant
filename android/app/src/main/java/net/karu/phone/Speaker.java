package net.karu.phone;

import android.content.Context;
import android.media.AudioAttributes;
import android.media.AudioFocusRequest;
import android.media.AudioFormat;
import android.media.AudioManager;
import android.media.AudioTrack;
import android.media.MediaPlayer;
import android.speech.tts.TextToSpeech;
import android.speech.tts.UtteranceProgressListener;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Says a reply in Karu's own voice (Piper, /voice/speak), a sentence group at a time, even while it's still arriving; music ducks meanwhile. */
final class Speaker {
    interface Level { void on(float v); }

    private static final int VOICE_WAIT_MS = 8000;   // not long in a car with no signal
    private final Context c;
    volatile Level level;   // how loud the voice is right now (0..1), for Karu's mouth
    private volatile int gen;
    private volatile MediaPlayer player;

    Speaker(Context c) { this.c = c.getApplicationContext(); }

    void stop() {
        gen++;
        MediaPlayer p = player;
        if (p != null) try { p.stop(); } catch (IllegalStateException ignored) {}
    }

    /** A reply still arriving (TalkActivity adds to it as /phone/talk streams it in): say() speaks each sentence once
     *  it's complete, while the rest is still being written. */
    static final class Live {
        private final StringBuilder text = new StringBuilder();
        private boolean ended;
        synchronized void add(String t) { text.append(t); notifyAll(); }
        synchronized void end() { ended = true; notifyAll(); }
        static Live of(String t) { Live l = new Live(); l.add(t); l.end(); return l; }
    }

    private static final Pattern END = Pattern.compile("[.!?\u2026]+[\"')\\]]*\\s+|\\n+");

    /** Blocks until said, stopped, or the server failed. */
    void say(String text) {
        if (clean(text).isEmpty()) return;
        say(Live.of(text));
    }

    /** Blocks until all of src is said (it has ended) or stop(). The first sentence goes to Piper alone, as soon as
     *  it's complete; then whole sentences up to ~250 characters, the next one fetched while this one plays. */
    void say(Live src) {
        int g = ++gen;
        AudioManager am = c.getSystemService(AudioManager.class);
        AudioFocusRequest focus = new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK)
                .setAudioAttributes(attrs()).build();
        am.requestAudioFocus(focus);
        ExecutorService fetch = Executors.newSingleThreadExecutor();
        int[] pos = {0};
        boolean[] offline = {false};
        try {
            Future<Object> next = fetch.submit(() -> fetchPart(src, pos, offline, g));
            while (true) {
                Object cur = next.get();   // a WAV, the words when Karu's voice can't be reached, or null: the end
                if (cur == null || g != gen) return;
                next = fetch.submit(() -> fetchPart(src, pos, offline, g));
                if (cur instanceof byte[]) play((byte[]) cur);
                else system((String) cur, g);   // no signal: the phone's own voice
            }
        } catch (IOException | InterruptedException | java.util.concurrent.ExecutionException ignored) {
            // the words are on screen anyway
        } finally {
            fetch.shutdownNow();
            am.abandonAudioFocusRequest(focus);
        }
    }

    private Object fetchPart(Live src, int[] pos, boolean[] offline, int g) throws InterruptedException, JSONException {
        String part = take(src, pos, g);
        if (part == null || offline[0]) return part;
        try {
            return Karu.request(c, "POST", "/voice/speak", "application/json",
                    new JSONObject().put("text", part).toString().getBytes(), VOICE_WAIT_MS);
        } catch (IOException e) {
            offline[0] = true;
            return part;
        }
    }

    /** The next part of src to say, waiting for it to be written; null at its end, or once stopped. */
    private String take(Live src, int[] pos, int g) throws InterruptedException {
        boolean first = pos[0] == 0;
        synchronized (src) {
            while (g == gen) {
                Matcher m = END.matcher(src.text);
                m.region(pos[0], src.text.length());
                int cut = -1;
                while (m.find()) {
                    if (!first && cut > pos[0] && m.end() - pos[0] > 250) break;
                    cut = m.end();
                    if (first) break;
                }
                if (cut > pos[0]) {
                    String p = clean(src.text.substring(pos[0], cut));
                    pos[0] = cut;
                    if (!p.isEmpty()) return p;
                    continue;
                }
                if (src.ended) {
                    String p = clean(src.text.substring(pos[0]));
                    pos[0] = src.text.length();
                    return p.isEmpty() ? null : p;
                }
                src.wait(200);   // (also to notice stop())
            }
            return null;
        }
    }

    private static String clean(String t) {
        t = t.replaceAll("https?://\\S+", "link").replaceAll("[*_`#>]", "").replaceAll("\\s+", " ").trim();
        return t.length() > 580 ? t.substring(0, 580) : t;
    }

    private static short[] gotIt;

    /** "Got it": the moment Karu stops listening, before he's understood anything. Two soft falling notes (880 then
     *  660 Hz, ~0.2 s), the dashboard's karuAck() too; not the rising tone of "Hey Karu". Doesn't wait. */
    static void ack(Context c) {
        try {
            int rate = 22050;
            if (gotIt == null) {
                short[] pcm = new short[rate * 22 / 100];
                double[][] notes = {{880, 0}, {660, 0.08}};
                for (double[] n : notes) {
                    int from = (int) (n[1] * rate);
                    for (int i = 0; from + i < pcm.length && i < rate * 14 / 100; i++) {
                        double t = i / (double) rate, env = t < 0.012 ? t / 0.012 : Math.exp(-(t - 0.012) * 45);
                        pcm[from + i] += (short) (Math.sin(2 * Math.PI * n[0] * t) * env * 0.16 * 32767);
                    }
                }
                gotIt = pcm;
            }
            AudioTrack a = new AudioTrack.Builder().setAudioAttributes(attrs())
                    .setAudioFormat(new AudioFormat.Builder().setEncoding(AudioFormat.ENCODING_PCM_16BIT).setSampleRate(rate)
                            .setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build())
                    .setTransferMode(AudioTrack.MODE_STATIC).setBufferSizeInBytes(gotIt.length * 2).build();
            a.write(gotIt, 0, gotIt.length);
            a.setNotificationMarkerPosition(gotIt.length - 1);
            a.setPlaybackPositionUpdateListener(new AudioTrack.OnPlaybackPositionUpdateListener() {
                @Override public void onMarkerReached(AudioTrack t) { t.release(); }
                @Override public void onPeriodicNotification(AudioTrack t) {}
            });
            a.play();
        } catch (RuntimeException ignored) {
            // no sound is fine
        }
    }

    /** Android's own text-to-speech, for when Karu's voice (Piper, on the server) can't be reached. */
    private void system(String text, int g) {
        TextToSpeech t = tts(c);
        if (t == null) return;
        CountDownLatch done = new CountDownLatch(1);
        t.setOnUtteranceProgressListener(new UtteranceProgressListener() {
            @Override public void onStart(String id) {}
            @Override public void onDone(String id) { done.countDown(); }
            @Override @Deprecated public void onError(String id) { done.countDown(); }
            @Override public void onStop(String id, boolean interrupted) { done.countDown(); }
        });
        t.setAudioAttributes(attrs());
        t.speak(text, TextToSpeech.QUEUE_FLUSH, null, "karu" + g);
        try {
            for (int i = 0; i < 600 && !done.await(100, TimeUnit.MILLISECONDS); i++) {
                if (g != gen) { t.stop(); return; }
            }
        } catch (InterruptedException ignored) {
        }
    }

    private static TextToSpeech systemVoice;
    private static volatile boolean systemVoiceReady;

    private static synchronized TextToSpeech tts(Context c) {
        CountDownLatch up = new CountDownLatch(1);
        if (systemVoice == null) {
            systemVoice = new TextToSpeech(c, s -> {
                systemVoiceReady = s == TextToSpeech.SUCCESS;
                if (systemVoiceReady) systemVoice.setLanguage(java.util.Locale.US);
                up.countDown();
            });
            try { up.await(3, TimeUnit.SECONDS); } catch (InterruptedException ignored) {}
        }
        return systemVoiceReady ? systemVoice : null;
    }

    private static AudioAttributes attrs() {
        return new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ASSISTANT)
                .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build();
    }

    private void play(byte[] wav) throws IOException {
        File f = new File(c.getCacheDir(), "say" + System.identityHashCode(this) + ".wav");
        try (FileOutputStream o = new FileOutputStream(f)) { o.write(wav); }
        MediaPlayer p = new MediaPlayer();
        CountDownLatch done = new CountDownLatch(1);
        try {
            p.setAudioAttributes(attrs());
            p.setDataSource(f.getPath());
            p.setOnCompletionListener(x -> done.countDown());
            p.setOnErrorListener((x, w, e) -> { done.countDown(); return true; });
            p.prepare();
            player = p;
            float[] env = envelope(wav);
            p.start();
            // stop() halts the player without a completion event, so wake up now and then to notice; meanwhile
            // tell Karu how loud this moment of the voice is
            while (!done.await(40, TimeUnit.MILLISECONDS)) {
                if (!p.isPlaying()) break;
                Level l = level;
                int i = p.getCurrentPosition() / 40;
                if (l != null && i < env.length) l.on(env[i]);
            }
            Level l = level;
            if (l != null) l.on(0);
        } catch (InterruptedException | IllegalStateException ignored) {
        } finally {
            player = null;
            p.release();
        }
    }

    /** Loudness every 40 ms of a 16-bit WAV (Piper's: mono, 22050 Hz), 0..1. */
    static float[] envelope(byte[] wav) {
        int rate = 22050, start = 44;
        if (wav.length > 44) rate = (wav[24] & 0xFF) | (wav[25] & 0xFF) << 8 | (wav[26] & 0xFF) << 16;
        int step = Math.max(1, rate / 25) * 2;   // 40 ms of 16-bit samples
        float[] out = new float[Math.max(0, (wav.length - start) / step)];
        for (int k = 0; k < out.length; k++) {
            double sum = 0;
            int from = start + k * step;
            for (int i = from; i + 1 < from + step; i += 2) { int v = (short) ((wav[i] & 0xFF) | wav[i + 1] << 8); sum += (double) v * v; }
            out[k] = (float) Math.min(1, Math.sqrt(sum / (step / 2)) / 6000);
        }
        return out;
    }
}
