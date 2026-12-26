package net.karu.phone;

import android.app.AlertDialog;
import android.app.Dialog;
import android.graphics.Bitmap;
import android.content.Intent;
import android.net.Uri;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.inputmethod.EditorInfo;
import android.widget.AbsListView;
import android.widget.BaseAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.GridView;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;

/**
 * Immich through Karu (/phone/photos): newest first, or Immich's smart search ("beach at sunset"). Needs an Immich
 * API key once, pasted here (your own Immich account's); Karu keeps it on the server.
 * Albums: yours (each with the share button: 🔒 Private → 🏠 Home, the dashboard sees it → 🌐 Everyone, shared in
 * Immich with the other person too) and those shared with you.
 */
final class PhotosPage extends Page {
    private static final String IMMICH_APP = "app.alextran.immich", IMMICH_WEB = BuildConfig.IMMICH_URL + "/photos/";
    private final List<JSONObject> items = new ArrayList<>();
    private EditText search;
    private TextView status;
    private LinearLayout setup;
    private GridView grid;
    private Grid adapter;
    private String query = "", next, album = "", albumName = "";
    private boolean loading, started;

    PhotosPage(TalkActivity a) { super(a); }

    @Override
    View build() {
        LinearLayout root = Ui.vbox(a);
        root.addView(Ui.header(a, "Photos", "↻", v -> find(query)));
        LinearLayout row = Ui.hbox(a);
        search = Ui.field(a, "Search: beach, Rex, birthday cake…");
        search.setImeOptions(EditorInfo.IME_ACTION_SEARCH);
        search.setOnEditorActionListener((v, id, e) -> { album = ""; find(search.getText().toString().trim()); return true; });
        row.addView(search, new LinearLayout.LayoutParams(0, -2, 1));
        Button go = Ui.button(a, "Search", true);
        go.setOnClickListener(v -> { album = ""; find(search.getText().toString().trim()); });
        row.addView(go);
        Button albums = Ui.button(a, "Albums", false);
        albums.setOnClickListener(v -> albums());
        row.addView(albums);
        root.addView(row);
        status = Ui.text(a, "", 14, Ui.DIM);
        status.setPadding(Ui.dp(a, 4), Ui.dp(a, 6), 0, Ui.dp(a, 6));
        root.addView(status);
        setup = buildSetup();
        setup.setVisibility(View.GONE);
        root.addView(setup);
        grid = new GridView(a);
        grid.setNumColumns(3);
        grid.setHorizontalSpacing(Ui.dp(a, 5));
        grid.setVerticalSpacing(Ui.dp(a, 5));
        grid.setVerticalScrollBarEnabled(false);
        adapter = new Grid();
        grid.setAdapter(adapter);
        grid.setOnItemClickListener((p, v, i, id) -> view(items.get(i)));
        grid.setOnScrollListener(new AbsListView.OnScrollListener() {
            @Override public void onScrollStateChanged(AbsListView v, int s) {}
            @Override public void onScroll(AbsListView v, int first, int visible, int total) {
                if (total > 0 && first + visible >= total - 12) more();
            }
        });
        root.addView(grid, new LinearLayout.LayoutParams(-1, 0, 1));
        return root;
    }

    @Override
    void shown() {
        if (!started) { started = true; find(query); }
    }

    @Override
    void open(JSONObject args) {
        String q = args.optString("q");
        album = "";
        view();
        search.setText(q);
        started = true;
        find(q);
    }

    private void find(String q) {
        query = q;
        next = null;
        items.clear();
        adapter.notifyDataSetChanged();
        status.setText(!album.isEmpty() ? "Album: " + albumName : q.isEmpty() ? "Newest first" : "Looking for “" + q + "”…");
        loading = false;
        more();
    }

    private void more() {
        if (loading || (next == null && !items.isEmpty())) return;
        loading = true;
        String q = query, path = "/phone/photos?q=" + enc(q) + (next != null ? "&next=" + enc(next) : "") + (album.isEmpty() ? "" : "&album=" + enc(album));
        bg(() -> Karu.getJson(a, path), r -> {
            loading = false;
            if (!q.equals(query)) return;
            setup.setVisibility(View.GONE);
            grid.setVisibility(View.VISIBLE);
            JSONArray got = r.optJSONArray("items");
            for (int i = 0; got != null && i < got.length(); i++) items.add(got.optJSONObject(i));
            next = r.isNull("next") ? null : r.optString("next");
            adapter.notifyDataSetChanged();
            status.setText(!album.isEmpty() ? "Album: " + albumName + (items.isEmpty() ? " (empty)" : "")
                    : items.isEmpty() ? "No photos" + (q.isEmpty() ? "" : " for “" + q + "”") : q.isEmpty() ? "Newest first" : "“" + q + "”");
        }, m -> {
            loading = false;
            if (m.contains("Immich key") || m.contains("refused the key")) {
                setup.setVisibility(View.VISIBLE);
                grid.setVisibility(View.GONE);
                status.setText(m.contains("refused") ? "Immich no longer accepts the key Karu has." : "");
            } else status.setText(m);
        });
    }

    private static final String[] SHARES = {"private", "home", "all"};
    private static final String[] SHARE_LABEL = {"🔒 Private", "🏠 Home", "🌐 Everyone"};

    private static int shareIndex(JSONObject al) {
        for (int k = 0; k < SHARES.length; k++) if (SHARES[k].equals(al.optString("share"))) return k;
        return 0;
    }

    /** Your albums and the ones shared with you; tap one to open it or, if it's yours, move its share button on. */
    private void albums() {
        status.setText("Loading albums…");
        bg(() -> Karu.getJson(a, "/phone/photos/albums"), r -> {
            status.setText("");
            JSONArray got = r.optJSONArray("albums");
            int n = got == null ? 0 : got.length();
            if (n == 0) { status.setText("No albums yet (make them in Immich)"); return; }
            String[] rows = new String[n];
            for (int i = 0; i < n; i++) {
                JSONObject al = got.optJSONObject(i);
                rows[i] = al.optString("name") + " (" + al.optInt("count") + ")  ·  "
                        + (al.optBoolean("mine") ? SHARE_LABEL[shareIndex(al)] : al.optString("owner_name") + "'s");
            }
            new AlertDialog.Builder(a).setTitle("Albums").setItems(rows, (d, w) -> album(got.optJSONObject(w)))
                    .setNegativeButton("Close", null).show();
        }, m -> status.setText(m));
    }

    private void album(JSONObject al) {
        if (!al.optBoolean("mine")) { openAlbum(al); return; }
        int i = shareIndex(al);
        String to = SHARES[(i + 1) % 3];
        new AlertDialog.Builder(a).setTitle(al.optString("name") + "  ·  " + SHARE_LABEL[i])
                .setItems(new String[]{"Open", "Share: " + SHARE_LABEL[(i + 1) % 3]}, (d, w) -> {
                    if (w == 0) { openAlbum(al); return; }
                    bg(() -> Karu.postJson(a, "/phone/photos/albums/" + al.optString("id") + "/access", new JSONObject().put("share", to), 20000),
                            r -> status.setText(al.optString("name") + ": " + (to.equals("private") ? "only you" : to.equals("home") ? "you and the dashboard" : "everyone (shared in Immich too)")),
                            m -> status.setText(m));
                }).setNegativeButton("Cancel", null).show();
    }

    private void openAlbum(JSONObject al) {
        album = al.optString("id");
        albumName = al.optString("name");
        search.setText("");
        find("");
    }

    private LinearLayout buildSetup() {
        LinearLayout s = Ui.card(a);
        s.addView(Ui.text(a, "Connect Immich (once)", 17, Ui.TEXT));
        s.addView(Ui.text(a, "In Immich: your profile picture → Account Settings → API Keys → New API Key "
                + "(all permissions is fine). Copy it and paste it here. Karu keeps it on your server, not on this phone.", 14, Ui.DIM));
        EditText key = Ui.field(a, "Immich API key");
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
        lp.setMargins(0, Ui.dp(a, 8), 0, 0);
        s.addView(key, lp);
        Button save = Ui.button(a, "Save", true);
        save.setOnClickListener(v -> {
            String k = key.getText().toString().trim();
            if (k.isEmpty()) return;
            status.setText("Checking the key…");
            bg(() -> Karu.postJson(a, "/phone/photos/key", new JSONObject().put("key", k), 20000),
                    r -> { key.setText(""); find(""); }, m -> status.setText(m));
        });
        s.addView(save);
        return s;
    }

    private void view(JSONObject p) {
        Dialog d = new Dialog(a, android.R.style.Theme_Black_NoTitleBar_Fullscreen);
        LinearLayout box = Ui.vbox(a);
        box.setBackgroundColor(0xFF000000);
        ImageView img = new ImageView(a);
        img.setScaleType(ImageView.ScaleType.FIT_CENTER);
        img.setOnClickListener(v -> d.dismiss());
        box.addView(img, new LinearLayout.LayoutParams(-1, 0, 1));
        String taken = p.optString("taken"), city = p.isNull("city") ? "" : p.optString("city");
        String when = taken.length() >= 16 ? taken.substring(8, 10) + "." + taken.substring(5, 7) + "." + taken.substring(0, 4) + "  " + taken.substring(11, 16) : "";
        TextView cap = Ui.text(a, when + (city.isEmpty() ? "" : "  ·  " + city) + ("VIDEO".equals(p.optString("type")) ? "  ·  video" : ""), 14, Ui.TEXT);
        cap.setGravity(Gravity.CENTER);
        cap.setPadding(0, Ui.dp(a, 8), 0, 0);
        box.addView(cap);
        LinearLayout row = Ui.hbox(a);
        row.setGravity(Gravity.CENTER);
        Button immich = Ui.button(a, "Open in Immich", false), close = Ui.button(a, "Close", true);
        immich.setOnClickListener(v -> {
            Intent i = a.getPackageManager().getLaunchIntentForPackage(IMMICH_APP);
            a.startActivity(i != null ? i : new Intent(Intent.ACTION_VIEW, Uri.parse(IMMICH_WEB + p.optString("id"))));
        });
        close.setOnClickListener(v -> d.dismiss());
        row.addView(immich);
        row.addView(close);
        row.setPadding(0, 0, 0, Ui.dp(a, 24));
        box.addView(row);
        d.setContentView(box);
        d.show();
        Bitmap thumb = Img.cached(thumb(p));
        if (thumb != null) img.setImageBitmap(thumb);
        Img.load(img, "/phone/photos/img/" + p.optString("id") + "?size=preview", 1600);
        if (thumb != null && img.getDrawable() == null) img.setImageBitmap(thumb);
    }

    private static String thumb(JSONObject p) { return "/phone/photos/img/" + p.optString("id") + "?size=thumbnail"; }

    private static String enc(String s) {
        try { return URLEncoder.encode(s, StandardCharsets.UTF_8.name()); } catch (Exception e) { return ""; }
    }

    private final class Grid extends BaseAdapter {
        @Override public int getCount() { return items.size(); }
        @Override public Object getItem(int i) { return items.get(i); }
        @Override public long getItemId(int i) { return i; }

        @Override
        public View getView(int i, View old, ViewGroup parent) {
            ImageView v = old instanceof ImageView ? (ImageView) old : new ImageView(a) {
                @Override protected void onMeasure(int w, int h) { super.onMeasure(w, w); }   // square
            };
            v.setScaleType(ImageView.ScaleType.CENTER_CROP);
            v.setBackground(Ui.round(a, Ui.CARD, 12));
            v.setClipToOutline(true);
            Img.load(v, thumb(items.get(i)), 300);
            return v;
        }
    }
}
