package net.karu.phone;

import android.Manifest;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.os.Bundle;
import android.os.RemoteException;
import android.speech.RecognitionService;
import android.speech.RecognizerIntent;
import android.speech.SpeechRecognizer;

import java.io.IOException;
import java.util.ArrayList;

/**
 * Speech-to-text through Karu's own Whisper (/voice/transcribe). Required of an assistant app; as the default
 * assistant it also answers other apps that ask the system to recognize speech.
 */
public class KaruRecognizer extends RecognitionService {
    private volatile Recorder rec;

    @Override
    protected void onStartListening(Intent intent, Callback cb) {
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            fail(cb, SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS);
            return;
        }
        String asked = intent.getStringExtra(RecognizerIntent.EXTRA_LANGUAGE);
        String lang = asked != null && asked.length() >= 2 ? asked.substring(0, 2).toLowerCase() : Karu.prefs(this).getString("lang", "en");
        Recorder r = new Recorder(this, false);
        rec = r;
        new Thread(() -> {
            try {
                cb.readyForSpeech(new Bundle());
                byte[] pcm = r.record(v -> { try { cb.rmsChanged(v * 10); } catch (RemoteException ignored) {} });
                if (rec != r) return;   // cancelled
                cb.endOfSpeech();
                if (pcm == null) { cb.error(SpeechRecognizer.ERROR_SPEECH_TIMEOUT); return; }
                String text = Karu.parse(Karu.request(this, "POST", "/voice/transcribe?language=" + lang,
                        "application/octet-stream", pcm, 90000)).optString("text").trim();
                if (text.isEmpty()) { cb.error(SpeechRecognizer.ERROR_NO_MATCH); return; }
                ArrayList<String> found = new ArrayList<>();
                found.add(text);
                Bundle b = new Bundle();
                b.putStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION, found);
                cb.results(b);
            } catch (RemoteException ignored) {
            } catch (IOException e) {
                fail(cb, SpeechRecognizer.ERROR_NETWORK);
            }
        }, "karu-recognize").start();
    }

    @Override
    protected void onStopListening(Callback cb) {
        Recorder r = rec;
        if (r != null) r.stop();
    }

    @Override
    protected void onCancel(Callback cb) {
        Recorder r = rec;
        rec = null;
        if (r != null) r.stop();
    }

    private static void fail(Callback cb, int code) {
        try { cb.error(code); } catch (RemoteException ignored) {}
    }
}
