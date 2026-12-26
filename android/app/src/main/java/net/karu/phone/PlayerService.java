package net.karu.phone;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.ServiceInfo;
import android.graphics.Bitmap;
import android.graphics.drawable.Icon;
import android.media.AudioAttributes;
import android.media.AudioFocusRequest;
import android.media.AudioManager;
import android.media.MediaMetadata;
import android.media.MediaPlayer;
import android.media.session.MediaSession;
import android.media.session.PlaybackState;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.PowerManager;

import org.json.JSONObject;

import java.io.File;
import java.util.ArrayList;
import java.util.List;

/**
 * The phone's own player for Karu's music (Navidrome through /phone/music/stream): plays on with the screen off,
 * with the usual controls in the notification and on the lock screen. Separate from the dashboard's player.
 * Through a weak signal: the song playing and the next few are downloaded meanwhile (SongCache) and played from the
 * phone once saved; a stream that stalls or breaks off carries on from the saved song, where it was.
 * The queue is songs as music.py's song_item gives them: {id, name, artist, album, duration, coverUrl}.
 */
public class PlayerService extends Service implements AudioManager.OnAudioFocusChangeListener {
    private static final String START = "start", TOGGLE = "toggle", NEXT = "next", PREV = "prev", STOP = "stop", DOWN = "down", LOVE = "love", CH = "music";
    private static final int NOTE = 2;
    static final List<JSONObject> queue = new ArrayList<>();
    static int index = -1;
    static boolean playing, preparing;
    static String problem = "";
    static Runnable listener;   // the Music screen, while it's open
    static final java.util.Set<String> liked = new java.util.HashSet<>();   // songs liked in this run: the heart stays filled
    private static PlayerService self;

    private final Handler main = new Handler(Looper.getMainLooper());
    private MediaPlayer mp;
    private MediaSession session;
    private AudioManager am;
    private AudioFocusRequest focus;
    private Bitmap art;
    private int gen;
    private boolean resumeOnGain;
    private boolean streaming, buffering;   // playing from the network (not a saved song); stalled meanwhile
    private int waitAt = -1;                // the stream gave out here: waiting for SongCache to save the song
    private int lastPos;                    // where it was, for after a broken stream (the player can't say then)
    private final Runnable tick = new Runnable() {
        @Override public void run() {
            if (mp != null && playing && !preparing) try { lastPos = mp.getCurrentPosition(); } catch (IllegalStateException ignored) {}
            main.postDelayed(this, 2000);
        }
    };
    private final BroadcastReceiver noisy = new BroadcastReceiver() {   // headphones out: stop blaring
        @Override public void onReceive(Context c, Intent i) { pause(); }
    };

    // ---------------- for the screens ----------------

    static void play(Context c, List<JSONObject> songs, int at) {
        if (songs.isEmpty()) return;
        queue.clear();
        queue.addAll(songs);
        index = Math.max(0, Math.min(at, songs.size() - 1));
        c.startForegroundService(new Intent(c, PlayerService.class).setAction(START));
    }

    static void send(Context c, String action) {
        if (self != null) { self.handle(action); return; }
        if (TOGGLE.equals(action) && current() != null) c.startForegroundService(new Intent(c, PlayerService.class).setAction(START));
    }

    static void toggle(Context c) { send(c, TOGGLE); }
    static void next(Context c) { send(c, NEXT); }
    static void prev(Context c) { send(c, PREV); }
    static void down(Context c) { send(c, DOWN); }
    static void love(Context c) { send(c, LOVE); }

    /** Running (playing or paused, with its notification), so "next" and "pause" are for it. */
    static boolean active() { return self != null; }

    // during a call with Karu (CallSession): Android refuses media the audio focus while the phone's in call mode, so the
    // music asked for in the call never started; it plays anyway, at this volume (-1: no call), so his ears hear you
    private static volatile float callVolume = -1;

    static void inCall(float v) {
        callVolume = v;
        PlayerService s = self;
        if (s != null && s.mp != null) {
            float x = v < 0 ? 1f : v;
            try { s.mp.setVolume(x, x); } catch (IllegalStateException ignored) {}
        }
    }

    static JSONObject current() { return index >= 0 && index < queue.size() ? queue.get(index) : null; }

    // ---------------- service ----------------

    @Override
    public void onCreate() {
        super.onCreate();
        self = this;
        am = getSystemService(AudioManager.class);
        getSystemService(NotificationManager.class).createNotificationChannel(new NotificationChannel(CH, "Music", NotificationManager.IMPORTANCE_LOW));
        session = new MediaSession(this, "Karu");
        session.setCallback(new MediaSession.Callback() {
            @Override public void onPlay() { resume(); }
            @Override public void onPause() { pause(); }
            @Override public void onSkipToNext() { next(); }
            @Override public void onSkipToPrevious() { prev(); }
            @Override public void onStop() { stopAll(); }
            @Override public void onSeekTo(long pos) { if (mp != null && !preparing) { mp.seekTo((int) pos); changed(); } }
        });
        session.setActive(true);
        registerReceiver(noisy, new IntentFilter(AudioManager.ACTION_AUDIO_BECOMING_NOISY), Context.RECEIVER_NOT_EXPORTED);
        main.post(tick);
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        startForeground(NOTE, notification(), ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK);
        handle(intent == null ? null : intent.getAction());
        return START_NOT_STICKY;
    }

    @Override
    public void onDestroy() {
        self = null;
        gen++;
        main.removeCallbacks(tick);
        release();
        session.release();
        try { unregisterReceiver(noisy); } catch (IllegalArgumentException ignored) {}
        playing = preparing = false;
        tell();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent i) { return null; }

    private void handle(String action) {
        if (action == null) return;
        switch (action) {
            case START: startTrack(); break;
            case TOGGLE: if (playing) pause(); else if (mp != null && !preparing) resume(); else startTrack(); break;
            case NEXT: rate("skip", position() < 30000); next(); break;
            case PREV: prev(); break;
            case DOWN: rate("down", true); next(); break;
            case LOVE: love(); break;
            case STOP: stopAll(); break;
        }
    }

    // what happens to a song goes to the server, for the owner's profile (X-Profile in Karu.open): it learns his taste
    private void rate(String event, boolean really) {
        JSONObject t = current();
        if (t == null || !really) return;
        Page.POOL.execute(() -> { try { Karu.postJson(this, "/music/rate", new JSONObject().put("event", event).put("track", t), 15000); } catch (Exception ignored) {} });
    }

    private void love() {
        JSONObject t = current();
        if (t == null || !liked.add(t.optString("id"))) return;
        rate("love", true);
        changed();
    }

    private void startTrack() {
        JSONObject t = current();
        if (t == null) { stopAll(); return; }
        int g = ++gen;
        release();
        playing = false;
        preparing = true;
        problem = "";
        waitAt = -1;
        String id = t.optString("id"), cover = t.optString("coverUrl");
        art = Img.cached(cover);
        changed();
        saveAhead();
        if (art == null && !cover.isEmpty()) Page.POOL.execute(() -> {   // the music doesn't wait for its cover
            Bitmap b = Img.fetch(this, cover, 512);
            if (b != null) main.post(() -> { if (g == gen) { art = b; changed(); } });
        });
        File saved = SongCache.ready(this, id);
        if (saved != null) { prepare(saved.getPath(), g, 0); return; }
        Page.POOL.execute(() -> {
            try {
                String url = Karu.getJson(this, "/phone/music/stream/" + id + "?json=1").optString("url");
                main.post(() -> { if (g == gen) prepare(Karu.url(this) + url + SongCache.quality(this), g, 0); });
            } catch (Exception e) {
                main.post(() -> { if (g == gen) stalled(0, "Can't reach Karu's music: " + e.getMessage()); });
            }
        });
    }

    /** The song playing and the next few, downloaded in that order. */
    private void saveAhead() {
        List<String> ids = new ArrayList<>();
        for (int i = Math.max(index, 0); i < queue.size() && i <= index + SongCache.AHEAD; i++) ids.add(queue.get(i).optString("id"));
        SongCache.ahead(this, ids, (id, ok) -> main.post(() -> saved(id, ok)));
    }

    /** SongCache got (or gave up on) a song: if it's the one stuck on the network, play on from the saved one. */
    private void saved(String id, boolean ok) {
        JSONObject t = current();
        if (self != this || t == null || !id.equals(t.optString("id"))) return;
        File f = ok ? SongCache.ready(this, id) : null;
        if (waitAt >= 0) {
            int at = waitAt;
            waitAt = -1;
            if (f != null) { problem = ""; release(); prepare(f.getPath(), gen, at); }
            else { release(); playing = preparing = false; problem = "No signal for the music. Press play to try again."; changed(); }
        } else if (f != null && streaming && buffering && mp != null) {
            int at = position();
            release();
            prepare(f.getPath(), gen, at);
        }
    }

    /** The stream broke off (or never came) at `at`: the saved song from there, or wait for it, or skip. */
    private void stalled(int at, String why) {
        JSONObject t = current();
        String id = t == null ? "" : t.optString("id");
        release();
        File f = SongCache.ready(this, id);
        if (f != null) { prepare(f.getPath(), gen, at); return; }
        if (!SongCache.pending(id)) saveAhead();   // it may have given up on it earlier
        if (SongCache.pending(id)) {
            waitAt = at;
            playing = false;
            preparing = true;
            problem = "Weak signal: still downloading the song…";
            changed();
            return;
        }
        fail(why);
    }

    private int position() {
        try { if (mp != null && !preparing) { int p = mp.getCurrentPosition(); if (p > 0) return p; } } catch (IllegalStateException ignored) {}
        return lastPos;
    }

    /** url: a stream link, or a saved song's path; starts `at` ms in. */
    private void prepare(String url, int g, int at) {
        mp = new MediaPlayer();
        streaming = url.startsWith("http");
        buffering = false;
        lastPos = at;
        try {
            mp.setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA)
                    .setContentType(AudioAttributes.CONTENT_TYPE_MUSIC).build());
            mp.setWakeMode(this, PowerManager.PARTIAL_WAKE_LOCK);
            mp.setDataSource(url);
            mp.setOnPreparedListener(p -> {
                if (g != gen) return;
                preparing = false;
                if (at > 0) p.seekTo(at);
                if (focus() || callVolume >= 0) {
                    if (callVolume >= 0) p.setVolume(callVolume, callVolume);
                    p.start(); playing = true;
                }
                changed();
            });
            mp.setOnInfoListener((p, what, extra) -> {
                if (g != gen) return false;
                if (what == MediaPlayer.MEDIA_INFO_BUFFERING_END) buffering = false;
                if (what == MediaPlayer.MEDIA_INFO_BUFFERING_START && streaming) {
                    buffering = true;
                    main.post(() -> {   // already saved meanwhile: no need to wait for the network
                        JSONObject t = current();
                        File f = t == null ? null : SongCache.ready(this, t.optString("id"));
                        if (g == gen && buffering && f != null) { int pos = position(); release(); prepare(f.getPath(), g, pos); }
                    });
                }
                return false;
            });
            mp.setOnCompletionListener(p -> {
                if (g != gen) return;
                JSONObject t = current();
                long len = t == null ? 0 : t.optLong("duration") * 1000;
                int pos = position();
                if (streaming && len > 0 && pos < len - 10000) stalled(pos, "That song wouldn't play; skipping.");   // cut off, not finished
                else { rate("full", true); next(); }
            });
            mp.setOnErrorListener((p, what, extra) -> {
                if (g != gen) return true;
                if (streaming) stalled(position(), "That song wouldn't play; skipping.");
                else { new File(url).delete(); fail("That song wouldn't play; skipping."); }   // a bad saved copy: download it again
                return true;
            });
            mp.prepareAsync();
        } catch (Exception e) {
            fail("That song wouldn't play; skipping.");
        }
    }

    /** One bad song shouldn't end the music: on to the next, if there is one. */
    private void fail(String why) {
        problem = why;
        preparing = false;
        if (index + 1 < queue.size()) { index++; startTrack(); } else { playing = false; changed(); }
    }

    private void pause() {
        if (mp == null || !playing) return;
        mp.pause();
        playing = false;
        changed();
    }

    private void resume() {
        if (mp == null || preparing) { if (current() != null && mp == null) startTrack(); return; }
        if (playing || (!focus() && callVolume < 0)) return;
        mp.start();
        playing = true;
        changed();
    }

    private void next() {
        if (index + 1 < queue.size()) { index++; startTrack(); }
        else { pause(); if (mp != null) mp.seekTo(0); changed(); }
    }

    private void prev() {
        if (mp != null && !preparing && mp.getCurrentPosition() > 5000) { mp.seekTo(0); changed(); return; }
        if (index > 0) { index--; startTrack(); }
    }

    private void stopAll() {
        gen++;
        release();
        playing = preparing = false;
        if (focus != null) am.abandonAudioFocusRequest(focus);
        tell();
        stopForeground(STOP_FOREGROUND_REMOVE);
        stopSelf();
    }

    private void release() {
        if (mp != null) { try { mp.release(); } catch (RuntimeException ignored) {} mp = null; }
    }

    private boolean focus() {
        if (focus == null) focus = new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN).setOnAudioFocusChangeListener(this)
                .setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).build()).build();
        return am.requestAudioFocus(focus) == AudioManager.AUDIOFOCUS_REQUEST_GRANTED;
    }

    @Override
    public void onAudioFocusChange(int change) {
        switch (change) {
            case AudioManager.AUDIOFOCUS_LOSS: resumeOnGain = false; pause(); break;
            case AudioManager.AUDIOFOCUS_LOSS_TRANSIENT: resumeOnGain = playing; pause(); break;
            case AudioManager.AUDIOFOCUS_LOSS_TRANSIENT_CAN_DUCK: if (mp != null) mp.setVolume(0.25f, 0.25f); break;   // Karu talking
            case AudioManager.AUDIOFOCUS_GAIN:
                if (mp != null) { float x = callVolume < 0 ? 1f : callVolume; mp.setVolume(x, x); }
                if (resumeOnGain) { resumeOnGain = false; resume(); }
                break;
        }
    }

    // ---------------- what shows: session, notification, the Music screen ----------------

    private void changed() {
        JSONObject t = current();
        if (t != null) {
            MediaMetadata.Builder m = new MediaMetadata.Builder()
                    .putString(MediaMetadata.METADATA_KEY_TITLE, t.optString("name"))
                    .putString(MediaMetadata.METADATA_KEY_ARTIST, t.optString("artist"))
                    .putString(MediaMetadata.METADATA_KEY_ALBUM, t.optString("album"))
                    .putLong(MediaMetadata.METADATA_KEY_DURATION, t.optLong("duration") * 1000);
            if (art != null) m.putBitmap(MediaMetadata.METADATA_KEY_ALBUM_ART, art);
            session.setMetadata(m.build());
        }
        long pos = mp != null && !preparing ? mp.getCurrentPosition() : 0;
        session.setPlaybackState(new PlaybackState.Builder()
                .setActions(PlaybackState.ACTION_PLAY | PlaybackState.ACTION_PAUSE | PlaybackState.ACTION_PLAY_PAUSE
                        | PlaybackState.ACTION_SKIP_TO_NEXT | PlaybackState.ACTION_SKIP_TO_PREVIOUS | PlaybackState.ACTION_STOP
                        | PlaybackState.ACTION_SEEK_TO)
                .setState(preparing ? PlaybackState.STATE_BUFFERING : playing ? PlaybackState.STATE_PLAYING : PlaybackState.STATE_PAUSED,
                        pos, playing ? 1f : 0f)
                .build());
        try { getSystemService(NotificationManager.class).notify(NOTE, notification()); } catch (SecurityException ignored) {}
        tell();
    }

    private static void tell() {
        Runnable l = listener;
        if (l != null) new Handler(Looper.getMainLooper()).post(l);
    }

    private PendingIntent act(String a, int code) {
        return PendingIntent.getService(this, code, new Intent(this, PlayerService.class).setAction(a), PendingIntent.FLAG_IMMUTABLE);
    }

    private Notification.Action button(int icon, String label, String action, int code) {
        return new Notification.Action.Builder(Icon.createWithResource(this, icon), label, act(action, code)).build();
    }

    private Notification notification() {
        JSONObject t = current();
        Intent open = new Intent(this, TalkActivity.class).setAction(TalkActivity.ACTION_TAB).putExtra("tab", "music");
        Notification.Builder b = new Notification.Builder(this, CH)
                .setSmallIcon(R.drawable.ic_mic)
                .setContentTitle(t == null ? "Karu music" : t.optString("name"))
                .setContentText(t == null ? "" : !problem.isEmpty() ? problem : preparing ? "Loading…" : t.optString("artist"))
                .setLargeIcon(art)
                .setOngoing(playing)   // paused: it can be swiped away (the five buttons replace the old Stop)
                .setVisibility(Notification.VISIBILITY_PUBLIC)
                .setContentIntent(PendingIntent.getActivity(this, 3, open, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT))
                .addAction(button(R.drawable.ic_down, "Less of this", DOWN, 14))
                .addAction(button(android.R.drawable.ic_media_previous, "Previous", PREV, 10))
                .addAction(button(playing ? android.R.drawable.ic_media_pause : android.R.drawable.ic_media_play, playing ? "Pause" : "Play", TOGGLE, 11))
                .addAction(button(android.R.drawable.ic_media_next, "Next", NEXT, 12))
                .addAction(button(t != null && liked.contains(t.optString("id")) ? R.drawable.ic_heart : R.drawable.ic_heart_off, "Like", LOVE, 15))
                .setStyle(new Notification.MediaStyle().setMediaSession(session.getSessionToken()).setShowActionsInCompactView(1, 2, 3));
        return b.build();
    }
}
