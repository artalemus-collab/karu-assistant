package net.karu.phone;

import android.content.Context;

import org.json.JSONObject;

import java.util.Arrays;

/** The words appearing while you talk: what's been recorded so far goes through Whisper again and again, on the phone if it has the model, else on the home server (/phone/hear, not kept). */
final class LiveText {
    interface Audio { byte[] soFar(); }
    interface Show {
        void text(String words);
        /** words: what Whisper heard of the first `bytes` of the recording (Recorder.heard: has it heard the end yet?) */
        default void text(String words, int bytes) { text(words); }
    }

    private static final int MIN_BYTES = 16000, MAX_BYTES = 16000 * 2 * 20;   // from half a second; the last 20 s is plenty
    private static final long EVERY_MS = 900;

    private LiveText() {}

    /** Runs until interrupted (the recording's over). */
    static Thread start(Context c, Audio audio, Show show) {
        Thread t = new Thread(() -> {
            int last = 0;
            while (!Thread.currentThread().isInterrupted()) {
                try {
                    boolean here = LocalSpeech.ready(c);
                    Thread.sleep(here ? 500 : EVERY_MS);
                    byte[] pcm = audio.soFar();
                    if (pcm == null || pcm.length < MIN_BYTES || pcm.length == last) continue;
                    last = pcm.length;
                    if (pcm.length > MAX_BYTES) pcm = Arrays.copyOfRange(pcm, pcm.length - MAX_BYTES, pcm.length);
                    String lang = Karu.prefs(c).getString("lang", "en");
                    String words = here && lang.equals("en") ? LocalSpeech.hear(c, pcm) : null;
                    if (words == null) {
                        JSONObject r = Karu.parse(Karu.request(c, "POST", "/phone/hear?language=" + lang, "application/octet-stream", pcm, 15000));
                        words = r.optString("text").trim();
                    }
                    if (!words.isEmpty() && !Thread.currentThread().isInterrupted()) show.text(words, last);
                } catch (InterruptedException e) {
                    return;
                } catch (Exception ignored) {   // the words just don't appear; the turn itself is unaffected
                }
            }
        }, "karu-live-text");
        t.start();
        return t;
    }
}
