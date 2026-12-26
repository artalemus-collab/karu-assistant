package net.karu.phone;

import android.content.Context;
import android.net.ConnectivityManager;

import com.k2fsa.sherpa.onnx.LibraryLoader;
import com.k2fsa.sherpa.onnx.OfflineModelConfig;
import com.k2fsa.sherpa.onnx.OfflineRecognizer;
import com.k2fsa.sherpa.onnx.OfflineRecognizerConfig;
import com.k2fsa.sherpa.onnx.OfflineStream;
import com.k2fsa.sherpa.onnx.OfflineWhisperModelConfig;

import java.io.File;
import java.io.IOException;

/**
 * Whisper on the phone itself (base.en, the Speech test's best): words in under half a second, with no signal. The model
 * comes once from the home server, on Wi-Fi. It takes about 560 MB while loaded, so it's let go after a minute of nothing,
 * and takes under a second to load again. Native code: if it ever takes the app down, App.whyDied sees it ("local_stage")
 * and switches this off, and Karu goes back to the server's Whisper.
 */
final class LocalSpeech {
    private static final String ID = "whisper-base", ENC = "base.en-encoder.int8.onnx", DEC = "base.en-decoder.int8.onnx", TOK = "base.en-tokens.txt";
    private static final long KEEP_MS = 60_000;
    private static final Object LOCK = new Object();
    private static OfflineRecognizer loaded;
    private static long usedAt;
    private static Thread idle;
    private static volatile Thread fetching;
    private static volatile String fetchNote = "";

    private LocalSpeech() {}

    private static File dir(Context c) { return new File(c.getFilesDir(), "whisper"); }

    private static boolean on(Context c) {
        return Karu.prefs(c).getBoolean("local_speech", true) && !Karu.prefs(c).getBoolean("local_off", false);
    }

    /** Switched on, and the whole model is here. */
    static boolean ready(Context c) {
        File d = dir(c);
        return on(c) && new File(d, ENC).exists() && new File(d, DEC).exists() && new File(d, TOK).exists();
    }

    /** For Settings. */
    static String status(Context c) {
        if (Karu.prefs(c).getBoolean("local_off", false)) return "Off: it crashed on this phone, so Karu uses the server";
        if (!Karu.prefs(c).getBoolean("local_speech", true)) return "Off: Karu uses the server";
        if (ready(c)) return "Ready: your words stay on this phone unless they need the server";
        if (fetching != null) return "Downloading the model (161 MB)…";
        return fetchNote.isEmpty() ? "Waiting for Wi-Fi to download the model (161 MB)" : fetchNote;
    }

    /** Fetches the model if it's missing: on Wi-Fi, or anyway when asked (Settings). */
    static void fetch(Context c0, boolean evenOnData) {
        Context c = c0.getApplicationContext();
        if (!on(c) || ready(c) || fetching != null) return;
        if (!evenOnData && c.getSystemService(ConnectivityManager.class).isActiveNetworkMetered()) return;
        Thread t = new Thread(() -> {
            try {
                File d = dir(c);
                d.mkdirs();
                // the big ones first: the tokens last, so ready() only sees a whole model
                for (String f : new String[]{ENC, DEC, TOK}) {
                    File to = new File(d, f);
                    if (!to.exists()) Karu.download(c, "/phone/speech-test/model/" + ID + "/" + f, to, 120000);
                }
                fetchNote = "";
            } catch (IOException e) {
                fetchNote = "Couldn't download the model yet: " + e.getMessage();
            } finally {
                fetching = null;
            }
        }, "karu-whisper-fetch");
        fetching = t;
        t.start();
    }

    /** The words, or null if it can't be done here (then the server's Whisper hears it). Blocks; one at a time. */
    static String hear(Context c, byte[] pcm16) {
        if (!ready(c)) return null;
        synchronized (LOCK) {
            try {
                stage(c, "run");
                if (loaded == null) loaded = load(c);
                float[] f = new float[pcm16.length / 2];
                for (int i = 0; i < f.length; i++) f[i] = (short) ((pcm16[2 * i] & 255) | (pcm16[2 * i + 1] << 8)) / 32768f;
                OfflineStream s = loaded.createStream();
                s.acceptWaveform(f, Recorder.RATE);
                loaded.decode(s);
                String text = loaded.getResult(s).getText().trim();
                s.release();
                usedAt = System.currentTimeMillis();
                stage(c, "ok");
                letGoLater();
                return text;
            } catch (Exception | Error e) {
                App.report(c, e);
                Karu.prefs(c).edit().putBoolean("local_off", true).apply();
                return null;
            }
        }
    }

    private static void stage(Context c, String s) { Karu.prefs(c).edit().putString("local_stage", s).commit(); }

    private static OfflineRecognizer load(Context c) {
        LibraryLoader.setAutoLoadEnabled(false);
        System.loadLibrary("sherpa-onnx-jni");
        File d = dir(c);
        OfflineModelConfig m = OfflineModelConfig.builder().setTokens(new File(d, TOK).getPath()).setNumThreads(2).setDebug(false).setProvider("cpu")
                .setWhisper(OfflineWhisperModelConfig.builder().setEncoder(new File(d, ENC).getPath()).setDecoder(new File(d, DEC).getPath())
                        .setLanguage("en").setTask("transcribe").build()).setModelType("whisper").build();
        return new OfflineRecognizer(OfflineRecognizerConfig.builder().setOfflineModelConfig(m).setDecodingMethod("greedy_search").build());
    }

    private static void letGoLater() {
        if (idle != null && idle.isAlive()) return;
        idle = new Thread(() -> {
            while (true) {
                try { Thread.sleep(KEEP_MS / 2); } catch (InterruptedException e) { return; }
                synchronized (LOCK) {
                    if (loaded == null) return;
                    if (System.currentTimeMillis() - usedAt > KEEP_MS) {
                        loaded.release();
                        loaded = null;
                        return;
                    }
                }
            }
        }, "karu-whisper-idle");
        idle.setDaemon(true);
        idle.start();
    }
}
