package net.karu.phone;

import android.view.View;
import android.view.inputmethod.EditorInfo;
import android.widget.Button;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/**
 * Karu's music library (Navidrome, music.py's endpoints) on the phone's own player: favourites, playlists (the
 * weekly mixes are playlists too), search; the song playing on top.
 */
final class MusicPage extends Page {
    private ImageView cover;
    private TextView song, artist, toggle, like, status, listTitle, back;
    private LinearLayout list;
    private EditText search;
    private boolean started;

    MusicPage(TalkActivity a) { super(a); }

    @Override
    View build() {
        LinearLayout root = Ui.vbox(a);
        root.addView(Ui.header(a, "Music", null, null));

        LinearLayout now = Ui.card(a);
        now.setOrientation(LinearLayout.HORIZONTAL);
        now.setGravity(android.view.Gravity.CENTER_VERTICAL);
        cover = new ImageView(a);
        cover.setScaleType(ImageView.ScaleType.CENTER_CROP);
        cover.setBackground(Ui.round(a, Ui.CARD2, 8));
        cover.setClipToOutline(true);
        now.addView(cover, new LinearLayout.LayoutParams(Ui.dp(a, 56), Ui.dp(a, 56)));
        LinearLayout words = Ui.vbox(a);
        words.setPadding(Ui.dp(a, 12), 0, Ui.dp(a, 4), 0);
        song = Ui.text(a, "Nothing playing", 16, Ui.TEXT);
        song.setSingleLine(true);
        artist = Ui.text(a, "", 13, Ui.DIM);
        artist.setSingleLine(true);
        words.addView(song);
        words.addView(artist);
        now.addView(words, new LinearLayout.LayoutParams(0, -2, 1));
        now.addView(control("👎", v -> PlayerService.down(a)));
        now.addView(control("⏮", v -> PlayerService.prev(a)));
        toggle = control("▶", v -> PlayerService.toggle(a));
        now.addView(toggle);
        now.addView(control("⏭", v -> PlayerService.next(a)));
        like = control("♡", v -> PlayerService.love(a));
        now.addView(like);
        root.addView(now);

        LinearLayout row = Ui.hbox(a);
        search = Ui.field(a, "Songs, artists, albums…");
        search.setImeOptions(EditorInfo.IME_ACTION_SEARCH);
        search.setOnEditorActionListener((v, id, e) -> { find(); return true; });
        row.addView(search, new LinearLayout.LayoutParams(0, -2, 1));
        Button go = Ui.button(a, "Search", true);
        go.setOnClickListener(v -> find());
        row.addView(go);
        root.addView(row);

        LinearLayout nav = Ui.hbox(a);
        back = Ui.text(a, "‹ Library  ", 15, Ui.ACCENT);
        back.setPadding(Ui.dp(a, 4), Ui.dp(a, 10), 0, Ui.dp(a, 6));
        back.setOnClickListener(v -> library());
        nav.addView(back);
        listTitle = Ui.text(a, "", 15, Ui.DIM);
        nav.addView(listTitle);
        root.addView(nav);
        status = Ui.text(a, "", 14, Ui.DIM);
        root.addView(status);

        ScrollView sv = new ScrollView(a);
        list = Ui.vbox(a);
        sv.addView(list);
        root.addView(sv, new LinearLayout.LayoutParams(-1, 0, 1));
        return root;
    }

    private TextView control(String g, View.OnClickListener click) {
        TextView t = Ui.text(a, g, 22, Ui.ACCENT);
        t.setPadding(Ui.dp(a, 6), Ui.dp(a, 4), Ui.dp(a, 6), Ui.dp(a, 4));
        t.setOnClickListener(click);
        return t;
    }

    @Override
    void shown() {
        PlayerService.listener = this::nowPlaying;
        nowPlaying();
        if (!started) { started = true; library(); }
    }

    @Override
    void hidden() { PlayerService.listener = null; }

    private void nowPlaying() {
        JSONObject t = PlayerService.current();
        song.setText(t == null ? "Nothing playing" : t.optString("name"));
        String sub = t == null ? "" : PlayerService.preparing ? "Loading…" : t.optString("artist");
        if (!PlayerService.problem.isEmpty()) sub = PlayerService.problem;
        artist.setText(sub);
        toggle.setText(PlayerService.playing ? "⏸" : "▶");
        like.setText(t != null && PlayerService.liked.contains(t.optString("id")) ? "♥" : "♡");
        Img.load(cover, t == null ? null : t.optString("coverUrl"), 200);
    }

    // ---------------- lists ----------------

    private void library() {
        back.setVisibility(View.GONE);
        listTitle.setText("Your library");
        status.setText("Loading…");
        bg(() -> Karu.getJson(a, "/music/playlists"), r -> {
            status.setText("");
            list.removeAllViews();
            // Karu's weekly mixes first, then the owner's own playlists; the ones imported with music folders
            // ("00-system_of_a_down-aerials-cdm-2002-eos") fold away behind one line
            List<JSONObject> mixes = new ArrayList<>(), own = new ArrayList<>(), imported = new ArrayList<>();
            JSONArray ps = r.optJSONArray("playlists");
            for (int i = 0; ps != null && i < ps.length(); i++) {
                JSONObject p = ps.optJSONObject(i);
                String n = p.optString("name");
                if (n.endsWith(" Mix")) mixes.add(p);
                else if (!n.contains(" ") && n.matches(".*[-_].*")) imported.add(p);
                else own.add(p);
            }
            LinearLayout card = Ui.card(a);
            LinearLayout fav = Ui.row(a, Ui.ACCENT, "★ Favourites", "");
            fav.setOnClickListener(v -> songs("Favourites", "/music/library/starred"));
            card.addView(fav);
            for (JSONObject p : mixes) card.addView(playlist(p, Ui.ACCENT));
            list.addView(card);
            if (!own.isEmpty() || !imported.isEmpty()) {
                list.addView(Ui.heading(a, "Playlists"));
                LinearLayout pc = Ui.card(a);
                for (JSONObject p : own) pc.addView(playlist(p, 0));
                if (!imported.isEmpty()) {
                    LinearLayout more = Ui.row(a, 0, "Imported from music folders", imported.size() + " ›");
                    more.setOnClickListener(v -> {
                        int at = pc.indexOfChild(more);
                        pc.removeView(more);
                        for (JSONObject p : imported) pc.addView(playlist(p, 0), at++);
                    });
                    pc.addView(more);
                }
                list.addView(pc);
            }
        }, m -> status.setText(m));
    }

    private View playlist(JSONObject p, int dot) {
        LinearLayout row = Ui.row(a, dot, p.optString("name"), p.optInt("songCount") + " songs");
        row.setOnClickListener(v -> songs(p.optString("name"), "/music/playlists/" + p.optString("id")));
        return row;
    }

    private void find() {
        String q = search.getText().toString().trim();
        if (q.isEmpty()) return;
        try { songs("“" + q + "”", "/music/library/songs?size=100&q=" + URLEncoder.encode(q, StandardCharsets.UTF_8.name())); }
        catch (java.io.UnsupportedEncodingException ignored) {}
    }

    /** A list of songs from any of music.py's answers ("songs" or a playlist's "tracks"), with Play and Shuffle. */
    private void songs(String title, String path) {
        back.setVisibility(View.VISIBLE);
        listTitle.setText(title);
        status.setText("Loading…");
        list.removeAllViews();
        bg(() -> Karu.getJson(a, path), r -> {
            JSONArray arr = r.has("tracks") ? r.optJSONArray("tracks") : r.optJSONArray("songs");
            List<JSONObject> got = new ArrayList<>();
            for (int i = 0; arr != null && i < arr.length(); i++) got.add(arr.optJSONObject(i));
            status.setText(got.isEmpty() ? "Nothing found." : "");
            if (got.isEmpty()) return;
            LinearLayout buttons = Ui.hbox(a);
            Button all = Ui.button(a, "▶ Play all", true), mix = Ui.button(a, "Shuffle", false);
            all.setOnClickListener(v -> PlayerService.play(a, got, 0));
            mix.setOnClickListener(v -> { List<JSONObject> s = new ArrayList<>(got); Collections.shuffle(s); PlayerService.play(a, s, 0); });
            buttons.addView(all);
            buttons.addView(mix);
            list.addView(buttons);
            LinearLayout card = Ui.card(a);
            for (int i = 0; i < got.size(); i++) {
                JSONObject s = got.get(i);
                int at = i;
                LinearLayout row = Ui.row(a, 0, s.optString("name") + (s.optString("artist").isEmpty() ? "" : "  ·  " + s.optString("artist")),
                        time(s.optInt("duration")));
                ((TextView) row.getChildAt(0)).setSingleLine(true);
                row.setOnClickListener(v -> PlayerService.play(a, got, at));
                card.addView(row);
            }
            list.addView(card);
        }, m -> status.setText(m));
    }

    private static String time(int s) { return s <= 0 ? "" : s / 60 + ":" + String.format(java.util.Locale.UK, "%02d", s % 60); }
}
