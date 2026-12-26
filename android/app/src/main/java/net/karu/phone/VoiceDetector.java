package net.karu.phone;

import android.content.Context;

import com.k2fsa.sherpa.onnx.LibraryLoader;
import com.k2fsa.sherpa.onnx.SileroVadModelConfig;
import com.k2fsa.sherpa.onnx.Vad;
import com.k2fsa.sherpa.onnx.VadModelConfig;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;

/**
 * "Is someone talking?", from a small model (Silero, through sherpa-onnx) on the phone: a voice rather than a loudness,
 * since a car is never quiet. Native code again: if it ever takes the app down, App.whyDied sees how far it had got and
 * sets vad_off, and Karu goes back to loudness rather than losing his ears (open() is then null).
 */
final class VoiceDetector {
    private static final int WINDOW = 512;   // what the model takes: 32 ms
    private static final String MODEL = "silero_vad.onnx";

    private final Context c;
    private final Vad vad;
    private final float[] window = new float[WINDOW];
    private int filled;
    private boolean voice;
    private static boolean proven;

    private VoiceDetector(Context c, Vad vad) {
        this.c = c;
        this.vad = vad;
    }

    /** null when it's off or wouldn't start: go by loudness. */
    static VoiceDetector open(Context c) {
        if (Karu.prefs(c).getBoolean("vad_off", false)) return null;
        try {
            stage(c, "open");
            LibraryLoader.setAutoLoadEnabled(false);
            System.loadLibrary("sherpa-onnx-jni");
            SileroVadModelConfig silero = SileroVadModelConfig.builder().setModel(model(c)).setThreshold(0.5f)
                    .setMinSilenceDuration(0.25f).setMinSpeechDuration(0.25f).setWindowSize(WINDOW).setMaxSpeechDuration(20f).build();
            Vad v = new Vad(VadModelConfig.builder().setSileroVadModelConfig(silero).setSampleRate(Recorder.RATE).setNumThreads(1)
                    .setProvider("cpu").setDebug(false).build());
            if (proven) stage(c, "ok");
            return new VoiceDetector(c, v);
        } catch (Throwable t) {
            App.report(c, t);
            Karu.prefs(c).edit().putBoolean("vad_off", true).apply();
            return null;
        }
    }

    private static String model(Context c) throws IOException {
        File f = new File(c.getFilesDir(), MODEL);
        if (Karu.prefs(c).getInt("vad_model", 0) != BuildConfig.VERSION_CODE || !f.exists()) {
            try (InputStream in = c.getAssets().open("vad/" + MODEL); FileOutputStream o = new FileOutputStream(f)) {
                byte[] b = new byte[65536];
                for (int r; (r = in.read(b)) > 0; ) o.write(b, 0, r);
            }
            Karu.prefs(c).edit().putInt("vad_model", BuildConfig.VERSION_CODE).apply();
        }
        return f.getPath();
    }

    private static void stage(Context c, String s) { Karu.prefs(c).edit().putString("vad_stage", s).commit(); }

    /** n more samples; is a voice going on now? */
    boolean push(short[] pcm, int n) {
        for (int i = 0; i < n; i++) {
            window[filled++] = pcm[i] / 32768f;
            if (filled == WINDOW) {
                filled = 0;
                if (!proven) stage(c, "run");
                vad.acceptWaveform(window);
                voice = vad.isSpeechDetected();
                vad.clear();   // (the finished stretches of speech it keeps: not needed here)
                if (!proven) {
                    proven = true;
                    stage(c, "ok");
                }
            }
        }
        return voice;
    }

    void reset() {
        vad.reset();
        filled = 0;
        voice = false;
    }

    void close() { vad.release(); }
}
