package net.karu.phone;

import android.Manifest;
import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.location.LocationManager;
import android.net.Uri;
import android.os.Bundle;
import android.provider.Settings;
import android.view.Gravity;
import android.view.View;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;
import java.util.regex.Pattern;

/**
 * Drive mode's screen, over Maps and only for a moment: START (the "Drive" shortcut, Settings) starts drive mode;
 * ASK (drive mode's Map tile) makes sure location is on (Android can't be made to switch it on: the
 * permission is asked for, and the location setting opened if it's off), then Karu asks "Where are we going?",
 * suggesting the places the owner drives to most (big tiles to tap, or say one: /phone/drive/places, kept on the server),
 * and Maps navigates there. MUSIC (the Music tile): Karu asks what music, clarify's way ("Something calm like reggae
 * and dub, or ...?", /phone/drive/music), with a few mixes, Favourites and Shuffle as tiles; a tile, or what's said
 * ("the calm one", "some jazz": /phone/drive/music/play), plays on the phone. A visible screen, so Android lets the
 * microphone listen.
 */
public class DriveActivity extends Activity {
    static final String START = "net.karu.phone.DRIVE", ASK = "net.karu.phone.DRIVE_ASK", MUSIC = "net.karu.phone.DRIVE_MUSIC";
    private static final Pattern CALM = Pattern.compile("(?i).*\\b(?:calm|chill|relax\\w*|quiet|slow|soft|mellow|gentle|easy|first)\\b.*"),
            LIVELY = Pattern.compile("(?i).*\\b(?:lively|livelier|energy|energetic|upbeat|loud|fast|party|dance|second)\\b.*"),
            PLAY = Pattern.compile("(?i)^(?:(?:ok(?:ay)?|so|well|um+|uh+|hey karu|maybe|let'?s (?:have|hear|listen to)|i want|i'?d like|"
                    + "play(?: me| us)?|put on)[, ]+)+");
    private static final Pattern NONE = Pattern.compile("(?i)^(?:no+|nope|nowhere|nothing|none|never ?mind|not sure|skip|cancel|"
            + "just (?:driving|drive|around)|no ?where in particular|i don'?t know)\\b.*");
    private static final Pattern LEAD = Pattern.compile("(?i)^(?:(?:ok(?:ay)?|so|well|um+|uh+|hey karu)[, ]+)*(?:(?:we(?:'re| are)|i'?m|i am) "
            + "(?:going|heading|driving) |(?:let'?s|please|can you|could you)? ?(?:go|drive|head|navigate|take (?:me|us)|get (?:me|us)|directions)"
            + "(?: me| us)? )?(?:to |towards )?(?:the way to )?");

    private int stage;   // 0: permission, 1: location setting, 2: asking, 3: done
    private boolean music;   // MUSIC: what to play, not where to
    private TextView line;
    private LinearLayout buttons, tiles;
    private volatile List<JSONObject> places = new ArrayList<>();
    private volatile boolean chosen;
    private volatile Recorder rec;
    private volatile Speaker voice;
    private volatile boolean gone;

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        if (START.equals(getIntent().getAction())) {
            if (!Karu.configured(this)) startActivity(new Intent(this, TalkActivity.class));
            else if (!DriveMode.start()) {
                Toast.makeText(this, "Drive mode needs Karu voice control: switch it on here", Toast.LENGTH_LONG).show();
                startActivity(new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS));
            }
            finish();
            return;
        }
        music = MUSIC.equals(getIntent().getAction());
        if (music) stage = 2;   // (no location needed)
        LinearLayout box = Ui.vbox(this);
        box.setBackground(Ui.round(this, 0xF511161D, 26));   // (drive mode's own night look)
        box.setPadding(Ui.dp(this, 22), Ui.dp(this, 16), Ui.dp(this, 22), Ui.dp(this, 16));
        line = Ui.text(this, music ? "🐻  What shall we play?" : "🐻  Where are we going?", 26, DriveMode.LIGHT);
        line.setTypeface(Ui.BOLD);
        box.addView(line);
        tiles = Ui.vbox(this);
        tiles.setPadding(0, Ui.dp(this, 12), 0, 0);
        box.addView(tiles, new LinearLayout.LayoutParams(-1, -2));
        buttons = Ui.hbox(this);
        buttons.setGravity(Gravity.END);
        buttons.setPadding(0, Ui.dp(this, 12), 0, 0);
        box.addView(buttons);
        LinearLayout root = Ui.vbox(this);
        root.setGravity(Gravity.CENTER);
        int rail = Ui.dp(this, 96), edge = Ui.dp(this, 16);   // clear of drive mode's rail, on whichever side it is
        boolean right = DriveMode.onRight(this);
        root.setPadding(right ? edge : rail, edge, right ? rail : edge, edge);
        root.addView(box, new LinearLayout.LayoutParams(-1, -2));
        root.setOnClickListener(v -> finish());
        setContentView(root);
        setButtons(false);
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (line == null) return;
        if (stage == 0) {
            stage = 1;
            if (checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED) {
                requestPermissions(new String[]{Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION}, 1);
                return;   // (back here after the answer)
            }
        }
        if (stage == 1) {
            stage = 2;
            if (!getSystemService(LocationManager.class).isLocationEnabled()) {
                Toast.makeText(this, "Turn on location for the map, then go back", Toast.LENGTH_LONG).show();
                startActivity(new Intent(Settings.ACTION_LOCATION_SOURCE_SETTINGS));
                return;
            }
        }
        if (stage == 2) { stage = 3; if (music) askMusic(); else ask(); }
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] perms, int[] results) {
        // onResume carries on, granted or not: Maps asks for itself too
    }

    @Override
    protected void onDestroy() {
        gone = true;
        Recorder r = rec;
        if (r != null) r.stop();
        Speaker v = voice;
        if (v != null) v.stop();
        super.onDestroy();
    }

    private void setButtons(boolean retry) {
        buttons.removeAllViews();
        if (retry) buttons.addView(button("Try again", true, v -> { if (music) askMusic(); else ask(); }));
        buttons.addView(button(music ? "No music" : "Just the map", !retry, v -> finish()));
    }

    private TextView button(String label, boolean primary, View.OnClickListener click) {
        TextView t = Ui.text(this, label, 18, primary ? DriveMode.GOLD : DriveMode.LIGHT);
        t.setTypeface(Ui.BOLD);
        t.setGravity(Gravity.CENTER);
        t.setPadding(Ui.dp(this, 24), Ui.dp(this, 14), Ui.dp(this, 24), Ui.dp(this, 14));
        t.setBackground(Ui.touch(this, DriveMode.keyShape(this, primary ? DriveMode.GOLD : DriveMode.KEY_EDGE, 22), 22));
        t.setOnClickListener(click);
        LinearLayout.LayoutParams l = new LinearLayout.LayoutParams(-2, -2);
        l.setMarginStart(Ui.dp(this, 10));
        t.setLayoutParams(l);
        return t;
    }

    private void ui(Runnable r) { runOnUiThread(() -> { if (!gone) r.run(); }); }

    private void ask() {
        line.setText("🐻  Where are we going?");
        setButtons(false);
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            line.setText("🐻  Karu can't use the microphone");
            return;
        }
        chosen = false;
        new Thread(() -> {
            if (places.isEmpty()) {
                try {
                    JSONArray ps = Karu.getJson(this, "/phone/drive/places").optJSONArray("places");
                    List<JSONObject> got = new ArrayList<>();
                    for (int i = 0; ps != null && i < ps.length(); i++) got.add(ps.optJSONObject(i));
                    places = got;
                    ui(this::showTiles);
                } catch (Exception ignored) {   // no suggestions, then
                }
            }
            List<JSONObject> ps = places;
            StringBuilder q = new StringBuilder("Where are we going?");
            for (int i = 0; i < Math.min(3, ps.size()); i++)
                q.append(i == 0 ? " " : i == Math.min(3, ps.size()) - 1 ? ", or " : ", ").append(ps.get(i).optString("name"));
            if (!ps.isEmpty()) q.append("?");
            Speaker v = new Speaker(this);
            voice = v;
            v.say(q.toString());
            if (gone || chosen) return;
            ui(() -> line.setText("🐻  Listening…  where to?"));
            Recorder r = new Recorder(this, false);
            rec = r;
            byte[] pcm = r.record(x -> {});
            if (gone || chosen) return;
            String heard = "";
            if (pcm != null) {
                ui(() -> line.setText("🐻  …"));
                try {
                    heard = Karu.parse(Karu.request(this, "POST", "/phone/hear?language=" + Karu.prefs(this).getString("lang", "en"),
                            "application/octet-stream", pcm, 30000)).optString("text").trim();
                } catch (Exception e) {
                    ui(() -> { line.setText("🐻  Can't reach Karu: say it again, or just drive"); setButtons(true); });
                    return;
                }
            }
            String said = heard.replaceAll("[.!?]+$", "").trim();
            if (said.isEmpty()) {
                ui(() -> { line.setText("🐻  I didn't catch that"); setButtons(true); });
                return;
            }
            String to = LEAD.matcher(said).replaceFirst("").replaceAll("(?i),? please$", "").trim();
            if (to.isEmpty()) to = said;
            JSONObject place = match(to, ps);
            if (place == null && NONE.matcher(said).matches()) { say(v, "Okay, just driving then."); ui(this::finish); return; }
            String dest = place != null ? place.optString("name") : to;
            if (gone || chosen) return;
            chosen = true;
            ui(() -> go(place != null ? place : placeFor(dest)));
            say(new Speaker(getApplicationContext()), "Okay, to " + dest + ".");   // (this screen is gone by then)
        }, "karu-drive-ask").start();
    }

    private static JSONObject placeFor(String said) {
        try { return new JSONObject().put("name", said).put("q", said); } catch (org.json.JSONException e) { return new JSONObject(); }
    }

    private void showTiles() { showTiles(places.subList(0, Math.min(4, places.size())), "📍 ", this::go); }

    /** Big tiles, four to a row; a tap stops the asking and picks it. */
    private void showTiles(List<JSONObject> items, String prefix, java.util.function.Consumer<JSONObject> pick) {
        tiles.removeAllViews();
        LinearLayout row = null;
        for (int i = 0; i < items.size(); i++) {
            JSONObject p = items.get(i);
            if (i % 4 == 0) {
                row = Ui.hbox(this);
                LinearLayout.LayoutParams rl = new LinearLayout.LayoutParams(-1, -2);
                rl.setMargins(0, Ui.dp(this, 4), 0, Ui.dp(this, 4));
                tiles.addView(row, rl);
            }
            TextView t = button(prefix + p.optString("name"), false, v -> {
                if (chosen) return;
                chosen = true;
                Recorder r = rec;
                if (r != null) r.stop();
                Speaker s = voice;
                if (s != null) s.stop();
                pick.accept(p);
            });
            t.setTextSize(21);
            t.setMaxLines(2);
            t.setMinHeight(Ui.dp(this, 84));
            t.setPadding(Ui.dp(this, 8), Ui.dp(this, 12), Ui.dp(this, 8), Ui.dp(this, 12));
            // (wrap, not match_parent: in a wrapping row with a filler, match_parent tiles came out 0 high, 4.14)
            LinearLayout.LayoutParams l = new LinearLayout.LayoutParams(0, -2, 1);
            l.setMargins(Ui.dp(this, 4), 0, Ui.dp(this, 4), 0);
            row.addView(t, l);
        }
        for (int k = items.size() % 4; k > 0 && k < 4; k++) row.addView(new View(this), new LinearLayout.LayoutParams(0, 0, 1));
    }

    private static final String[][] ORDINALS = {{"first", "one", "1"}, {"second", "two", "2"}, {"third", "three", "3"}, {"fourth", "four", "4"}};

    /** One of the places, by its name as heard ("Mum", "home", "go home") or "the second one"; null if none. */
    static JSONObject match(String said, List<JSONObject> ps) {
        String s = norm(said);
        if (s.isEmpty()) return null;
        for (int i = 0; i < Math.min(ORDINALS.length, ps.size()); i++)
            for (String o : ORDINALS[i]) if (s.matches("(?:the )?" + o + "(?: one| place)?")) return ps.get(i);
        String[] w = s.split(" ");
        JSONObject best = null;
        int bestD = Integer.MAX_VALUE;
        for (JSONObject p : ps) {
            String n = norm(p.optString("name"));
            if (n.isEmpty()) continue;
            int k = n.split(" ").length, allow = Math.max(1, n.length() / 4);
            for (int i = 0; i + k <= w.length; i++) {   // its words anywhere in what was said, about right
                if (w.length > k + 3) break;   // a longer sentence is somewhere else ("home depot on Main Street")
                int d = distance(String.join(" ", java.util.Arrays.copyOfRange(w, i, i + k)), n);
                if (d <= allow && d < bestD) { bestD = d; best = p; }
            }
        }
        return best;
    }

    private static String norm(String s) {
        return s.toLowerCase(java.util.Locale.ROOT).replaceAll("[^\\p{L}\\p{N} ]+", " ").replaceAll("\\s+", " ").trim();
    }

    private static int distance(String a, String b) {
        int[] prev = new int[b.length() + 1], cur = new int[b.length() + 1];
        for (int j = 0; j <= b.length(); j++) prev[j] = j;
        for (int i = 1; i <= a.length(); i++) {
            cur[0] = i;
            for (int j = 1; j <= b.length(); j++)
                cur[j] = Math.min(Math.min(cur[j - 1] + 1, prev[j] + 1), prev[j - 1] + (a.charAt(i - 1) == b.charAt(j - 1) ? 0 : 1));
            int[] t = prev; prev = cur; cur = t;
        }
        return prev[b.length()];
    }

    /** Maps navigates to it (by its coordinates, if it has them), and the server counts the trip. */
    private void go(JSONObject p) {
        String name = p.optString("name");
        String q = p.has("lat") ? p.optDouble("lat") + "," + p.optDouble("lon") : p.optString("q", name);
        Context app = getApplicationContext();
        new Thread(() -> {
            try { Karu.postJson(app, "/phone/drive/went", new JSONObject().put("name", name).put("q", q), 15000); }
            catch (Exception ignored) {}
        }).start();
        navigate(name, q);
    }

    private void say(Speaker v, String s) {
        if (Karu.prefs(this).getBoolean("speak", true)) v.say(s);
    }

    private void navigate(String dest, String q) {
        line.setText("🐻  To " + dest);
        Intent nav = new Intent(Intent.ACTION_VIEW, Uri.parse("google.navigation:q=" + Uri.encode(q))).setPackage(DriveMode.MAPS);
        if (nav.resolveActivity(getPackageManager()) == null)
            nav = new Intent(Intent.ACTION_VIEW, Uri.parse("geo:0,0?q=" + Uri.encode(q)));
        try { startActivity(nav.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)); }
        catch (RuntimeException e) { Toast.makeText(this, "No maps app to navigate with", Toast.LENGTH_LONG).show(); }
        finish();
    }
    // ---------------- what music ----------------

    private volatile List<JSONObject> choices = new ArrayList<>();   // {name, q} or {name, path}

    private void askMusic() {
        line.setText("🐻  What shall we play?");
        setButtons(false);
        chosen = false;
        new Thread(() -> {
            String q = "What shall we play?";
            List<JSONObject> got = new ArrayList<>();
            for (int tries = 0; tries < 2 && got.isEmpty() && !gone; tries++) {
                try {
                    JSONObject r = Karu.getJson(this, "/phone/drive/music");
                    JSONArray cs = r.optJSONArray("choices");
                    for (int i = 0; cs != null && i < cs.length(); i++) {
                        JSONObject ch = cs.optJSONObject(i);
                        got.add(new JSONObject(ch.toString()).put("name", ch.optString("label")));
                    }
                    q = r.optString("say", q);
                } catch (Exception ignored) {}
            }
            if (got.isEmpty()) {   // no mixes from Karu: still something to tap
                try {
                    got.add(new JSONObject().put("name", "♥ Favourites").put("path", "/music/library/starred"));
                    got.add(new JSONObject().put("name", "🔀 Shuffle").put("q", ""));
                } catch (org.json.JSONException ignored) {}
                q = "I couldn't get the mixes. Favourites, or shuffle?";
                ui(() -> setButtons(true));
            }
            choices = got;
            ui(() -> showTiles(choices, "", this::play));
            if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) return;   // (tiles only)
            Speaker v = new Speaker(this);
            voice = v;
            v.say(q);
            if (gone || chosen) return;
            ui(() -> line.setText("🐻  Listening…  what music?"));
            Recorder r = new Recorder(this, false);
            rec = r;
            byte[] pcm = r.record(x -> {});
            if (gone || chosen) return;
            String heard = "";
            if (pcm != null) {
                ui(() -> line.setText("🐻  …"));
                try {
                    heard = Karu.parse(Karu.request(this, "POST", "/phone/hear?language=" + Karu.prefs(this).getString("lang", "en"),
                            "application/octet-stream", pcm, 30000)).optString("text").trim();
                } catch (Exception e) {
                    ui(() -> { line.setText("🐻  Can't reach Karu: say it again, or tap one"); setButtons(true); });
                    return;
                }
            }
            String said = heard.replaceAll("[.!?]+$", "").trim();
            if (said.isEmpty()) { ui(() -> { line.setText("🐻  I didn't catch that: tap one"); setButtons(true); }); return; }
            if (NONE.matcher(said).matches()) { ui(this::finish); return; }
            String what = PLAY.matcher(said).replaceFirst("").replaceAll("(?i),? please$", "").trim();
            List<JSONObject> cs = choices;
            JSONObject ch = match(what, cs);   // a tile's name, or "the second one"
            if (ch == null && cs.size() >= 2 && what.split(" ").length <= 5) {   // "something calm", "the lively one": the question's two
                if (CALM.matcher(what).matches() && !LIVELY.matcher(what).matches()) ch = cs.get(0);
                else if (LIVELY.matcher(what).matches() && !CALM.matcher(what).matches()) ch = cs.get(1);
            }
            if (gone || chosen) return;
            chosen = true;
            JSONObject pick = ch != null ? ch : placeFor(what);
            ui(() -> play(pick));
        }, "karu-drive-music").start();
    }

    /** A tile's mix (or Favourites, or what was said) plays on the phone; this screen goes, and drive mode shows the controls. */
    private void play(JSONObject ch) {
        String label = ch.optString("name");
        line.setText("🐻  " + label + "…");
        Context app = getApplicationContext();
        boolean speak = Karu.prefs(this).getBoolean("speak", true);
        new Thread(() -> {
            String say;
            List<JSONObject> songs = new ArrayList<>();
            try {
                JSONArray arr;
                if (ch.has("path")) {
                    JSONObject r = Karu.getJson(app, ch.optString("path"));
                    arr = r.has("tracks") ? r.optJSONArray("tracks") : r.optJSONArray("songs");
                    say = "Playing " + label.replaceAll("^\\W+", "") + ".";
                } else {
                    JSONObject r = Karu.getJson(app, "/phone/drive/music/play?q=" + Uri.encode(ch.optString("q", label)));
                    JSONObject a = r.optJSONObject("action");
                    arr = a == null ? null : a.optJSONArray("tracks");
                    say = r.optString("say");
                }
                for (int i = 0; arr != null && i < arr.length(); i++) songs.add(arr.optJSONObject(i));
                if (ch.has("path")) java.util.Collections.shuffle(songs);
            } catch (Exception e) {
                say = "I can't reach the music right now.";
            }
            String s = songs.isEmpty() && say.startsWith("Playing") ? label + " has no songs." : say;
            if (speak && !songs.isEmpty() && !s.isEmpty()) new Speaker(app).say(s.replace(" on your phone", ""));   // (then the music)
            runOnUiThread(() -> {
                if (!songs.isEmpty()) PlayerService.play(app, songs.subList(0, Math.min(100, songs.size())), 0);
                else Toast.makeText(app, s, Toast.LENGTH_LONG).show();
                if (!gone) finish();
            });
        }, "karu-drive-play").start();
    }
}
