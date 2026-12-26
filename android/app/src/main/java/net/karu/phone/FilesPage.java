package net.karu.phone;

import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.Context;
import android.content.Intent;
import android.database.Cursor;
import android.net.Uri;
import android.provider.OpenableColumns;
import android.graphics.drawable.ColorDrawable;
import android.view.View;
import android.view.ViewGroup;
import android.view.inputmethod.EditorInfo;
import android.widget.BaseAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ListView;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.function.Consumer;

/**
 * The owner's drive (Filebrowser on the server, ~/drive) through Karu (/phone/files): browse folders, search by name, open a
 * file in the phone's own app (downloaded to the cache, handed over by DriveFiles), share it, upload, new folder.
 * Tap a file to open it, hold it to send it or share a link to it; Back goes up a folder.
 * Per user (the server's drive.py): your folder, Home's, and what the others share with you. Next to each of yours, the
 * share button: 🔒 Private → 🏠 Home (the dashboard sees it) → 🌐 Everyone; tap to move it on.
 */
final class FilesPage extends Page {
    private final List<JSONObject> items = new ArrayList<>();
    private EditText search;
    private TextView where, status;
    private Button up, folder;
    private Rows adapter;
    private String path = "/", query = "";
    private boolean started;

    FilesPage(TalkActivity a) { super(a); }

    @Override
    View build() {
        LinearLayout root = Ui.vbox(a);
        root.addView(Ui.header(a, "Files", "↻", v -> reload()));
        LinearLayout row = Ui.hbox(a);
        search = Ui.field(a, "Find by name: passport, invoice…");
        search.setImeOptions(EditorInfo.IME_ACTION_SEARCH);
        search.setOnEditorActionListener((v, id, e) -> { find(search.getText().toString().trim()); return true; });
        row.addView(search, new LinearLayout.LayoutParams(0, -2, 1));
        Button go = Ui.button(a, "Search", true);
        go.setOnClickListener(v -> find(search.getText().toString().trim()));
        row.addView(go);
        root.addView(row);

        LinearLayout bar = Ui.hbox(a);
        where = Ui.text(a, "/", 15, Ui.TEXT);
        where.setPadding(Ui.dp(a, 4), 0, Ui.dp(a, 6), 0);
        where.setOnClickListener(v -> back());
        bar.addView(where, new LinearLayout.LayoutParams(0, -2, 1));
        up = Ui.button(a, "Upload", false); folder = Ui.button(a, "＋ Folder", false);
        up.setOnClickListener(v -> new AlertDialog.Builder(a).setTitle("Upload to " + (path.equals("/") ? "Drive" : path))
                .setItems(new String[]{"Files", "A folder (with everything in it)"}, (d, w) -> { if (w == 0) pickAndUpload(); else pickFolderAndUpload(); })
                .setNegativeButton("Cancel", null).show());
        folder.setOnClickListener(v -> newFolder());
        bar.addView(up);
        bar.addView(folder);
        root.addView(bar);

        status = Ui.text(a, "", 14, Ui.DIM);
        status.setPadding(Ui.dp(a, 4), Ui.dp(a, 4), 0, Ui.dp(a, 4));
        root.addView(status);

        ListView list = new ListView(a);
        list.setDivider(new ColorDrawable(Ui.CARD2));
        list.setDividerHeight(1);
        adapter = new Rows();
        list.setAdapter(adapter);
        list.setOnItemClickListener((p, v, i, id) -> tap(items.get(i)));
        list.setOnItemLongClickListener((p, v, i, id) -> {
            JSONObject f = items.get(i);
            if (!f.optBoolean("dir")) hold(f);
            return true;
        });
        root.addView(list, new LinearLayout.LayoutParams(-1, 0, 1));
        prune();
        return root;
    }

    @Override
    void shown() {
        if (!started) { started = true; load("/"); }
    }

    @Override
    void open(JSONObject args) {
        String q = args.optString("q");
        view();
        started = true;
        search.setText(q);
        if (q.isEmpty()) load(path); else find(q);
    }

    @Override
    boolean back() {
        if (!query.isEmpty()) { search.setText(""); load(path); return true; }
        if (path.equals("/")) return false;
        load(parent(path));
        return true;
    }

    private void reload() {
        if (query.isEmpty()) load(path); else find(query);
    }

    private void load(String p) {
        query = "";
        path = p;
        where.setText(p.equals("/") ? "Drive" : "⬆ " + p);
        status.setText("Loading…");
        bg(() -> Karu.getJson(a, "/phone/files?path=" + enc(p)), r -> {
            if (!query.isEmpty() || !p.equals(path)) return;
            show(r.optJSONArray("items"));
            boolean add = r.optBoolean("can_add", true) || p.equals("/");   // (at the top, uploads land in your own folder)
            up.setEnabled(add); folder.setEnabled(add);
            status.setText(items.isEmpty() ? "Empty folder" : add ? "" : "Shared with you by " + (r.optJSONObject("here") != null ? r.optJSONObject("here").optString("owner_name") : "someone") + ": you can open, not add");
        }, m -> status.setText(m));
    }

    private void find(String q) {
        if (q.isEmpty()) { load(path); return; }
        query = q;
        where.setText("⬆ Search: “" + q + "”");
        status.setText("Looking for “" + q + "”…");
        show(null);
        bg(() -> Karu.getJson(a, "/phone/files/search?q=" + enc(q)), r -> {
            if (!q.equals(query)) return;
            show(r.optJSONArray("items"));
            status.setText(items.isEmpty() ? "Nothing named like “" + q + "”" : "");
        }, m -> status.setText(m));
    }

    private void show(JSONArray got) {
        items.clear();
        for (int i = 0; got != null && i < got.length(); i++) items.add(got.optJSONObject(i));
        adapter.notifyDataSetChanged();
    }

    private void tap(JSONObject f) {
        if (f.optBoolean("dir")) { search.setText(""); load(f.optString("path")); }
        else fetch(f, false);
    }

    private static final String[] LASTS = {"1 hour", "1 day", "3 days", "1 week", "30 days"};
    private static final int[] HOURS = {1, 24, 72, 168, 720};

    /** Holding a file: send the file itself, or a link to it that anyone can open until it expires (share.py). */
    private void hold(JSONObject f) {
        new AlertDialog.Builder(a).setTitle(f.optString("name"))
                .setItems(new String[]{"Send the file", "Share a link…"}, (d, w) -> { if (w == 0) fetch(f, true); else linkFor(f); })
                .show();
    }

    private void linkFor(JSONObject f) {
        String name = f.optString("name");
        new AlertDialog.Builder(a).setTitle("Link to " + name + " lasts")
                .setItems(LASTS, (d, w) -> {
                    status.setText("Making a link…");
                    bg(() -> Karu.postJson(a, "/phone/files/share",
                            new JSONObject().put("path", f.optString("path")).put("hours", HOURS[w]), 20000), r -> {
                        status.setText("Link to " + name + " works until " + r.optString("until") + "");
                        String url = r.optString("url");
                        Intent i = new Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, url)
                                .putExtra(Intent.EXTRA_SUBJECT, name);
                        a.startActivity(Intent.createChooser(i, "Link to " + name));
                    }, m -> status.setText(m));
                })
                .setNegativeButton("Cancel", null).show();
    }

    /** Downloads f into the cache (once per version) and opens it in the phone's app for it, or shares it. */
    private void fetch(JSONObject f, boolean share) {
        String name = f.optString("name"), p = f.optString("path");
        status.setText((share ? "Getting " : "Opening ") + name + "…");
        bg(() -> {
            String key = Integer.toHexString((p + "|" + f.optString("modified") + "|" + f.optLong("size")).hashCode());
            File dir = new File(DriveFiles.dir(a), key), file = new File(dir, name);
            if (!file.isFile()) {
                if (!dir.isDirectory() && !dir.mkdirs()) throw new IOException("No room on the phone");
                Karu.download(a, "/phone/files/raw?path=" + enc(p), file, 120000);
            }
            return file;
        }, file -> {
            status.setText("");
            Uri u = DriveFiles.uri(file);
            String type = DriveFiles.mime(name);
            Intent i;
            if (share) {
                i = new Intent(Intent.ACTION_SEND).setType(type).putExtra(Intent.EXTRA_STREAM, u);
                i.setClipData(ClipData.newRawUri(name, u));
                i = Intent.createChooser(i, name);
            } else i = new Intent(Intent.ACTION_VIEW).setDataAndType(u, type);
            i.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
            try { a.startActivity(i); }
            catch (ActivityNotFoundException e) { status.setText("No app on this phone opens " + name + ". Hold it to share it instead."); }
        }, m -> status.setText(m));
    }

    private void pickAndUpload() {
        String folder = path;
        Intent i = new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*")
                .putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
        a.pick(i, data -> {
            List<Uri> uris = new ArrayList<>();
            if (data != null && data.getClipData() != null)
                for (int k = 0; k < data.getClipData().getItemCount(); k++) uris.add(data.getClipData().getItemAt(k).getUri());
            else if (data != null && data.getData() != null) uris.add(data.getData());
            if (uris.isEmpty()) return;
            bg(() -> upload(a, uris, folder, m -> a.ui(() -> status.setText(m))), m -> {
                if (query.isEmpty() && folder.equals(path)) load(path);
                status.setText(m);
            }, m -> status.setText(m));
        });
    }

    /** A whole folder: Android's folder picker, then every file in it (and in its folders) keeps its place under path. */
    private void pickFolderAndUpload() {
        String folder = path;
        a.pick(new Intent(Intent.ACTION_OPEN_DOCUMENT_TREE), data -> {
            Uri tree = data == null ? null : data.getData();
            if (tree == null) return;
            bg(() -> {
                a.ui(() -> status.setText("Looking in the folder…"));
                List<Uri> uris = new ArrayList<>();
                List<String> dirs = new ArrayList<>();
                String top = android.provider.DocumentsContract.getTreeDocumentId(tree);
                String name = treeName(a, tree, top);
                walk(a, tree, top, (folder.equals("/") ? "" : folder) + "/" + name, uris, dirs, 0);
                if (uris.isEmpty()) return "That folder is empty.";
                return upload(a, uris, dirs, m -> a.ui(() -> status.setText(m)));
            }, m -> {
                if (query.isEmpty() && folder.equals(path)) load(path);
                status.setText(m);
            }, m -> status.setText(m));
        });
    }

    private static String treeName(Context c, Uri tree, String doc) {
        Uri u = android.provider.DocumentsContract.buildDocumentUriUsingTree(tree, doc);
        try (Cursor q = c.getContentResolver().query(u, new String[]{android.provider.DocumentsContract.Document.COLUMN_DISPLAY_NAME}, null, null, null)) {
            if (q != null && q.moveToFirst() && q.getString(0) != null) return q.getString(0).replace("/", "-");
        } catch (RuntimeException ignored) {}
        return "Folder";
    }

    /** Every file under doc (depth-first), each with the drive folder it goes to. */
    private static void walk(Context c, Uri tree, String doc, String dest, List<Uri> uris, List<String> dirs, int depth) {
        if (depth > 12) return;
        Uri kids = android.provider.DocumentsContract.buildChildDocumentsUriUsingTree(tree, doc);
        String[] cols = {android.provider.DocumentsContract.Document.COLUMN_DOCUMENT_ID, android.provider.DocumentsContract.Document.COLUMN_DISPLAY_NAME,
                android.provider.DocumentsContract.Document.COLUMN_MIME_TYPE};
        try (Cursor q = c.getContentResolver().query(kids, cols, null, null, null)) {
            while (q != null && q.moveToNext()) {
                String id = q.getString(0), n = q.getString(1) == null ? "file" : q.getString(1).replace("/", "-");
                if (n.startsWith(".")) continue;   // hidden files (.nomedia, .thumbnails)
                if (android.provider.DocumentsContract.Document.MIME_TYPE_DIR.equals(q.getString(2))) walk(c, tree, id, dest + "/" + n, uris, dirs, depth + 1);
                else { uris.add(android.provider.DocumentsContract.buildDocumentUriUsingTree(tree, id)); dirs.add(dest); }
            }
        } catch (RuntimeException ignored) {}
    }

    private void newFolder() {
        EditText name = Ui.field(a, "Folder name");
        new AlertDialog.Builder(a).setTitle("New folder in " + (path.equals("/") ? "Drive" : path)).setView(name)
                .setPositiveButton("Create", (d, w) -> {
                    String n = name.getText().toString().trim().replace("/", "-");
                    if (n.isEmpty()) return;
                    String p = (path.equals("/") ? "" : path) + "/" + n;
                    bg(() -> Karu.postJson(a, "/phone/files/folder", new JSONObject().put("path", p), 20000),
                            r -> load(p), m -> status.setText(m));
                })
                .setNegativeButton("Cancel", null).show();
    }

    /**
     * Blocking: streams each picked or shared file into the drive folder, saying how far it got. Returns the summary
     * ("Uploaded 3 files."). Also "Save to Karu drive" in the share sheet (ShareActivity).
     */
    static String upload(Context c, List<Uri> uris, String folder, Consumer<String> progress) {
        List<String> dirs = new ArrayList<>();
        for (int k = 0; k < uris.size(); k++) dirs.add(folder);
        return upload(c, uris, dirs, progress);
    }

    /** The same, each file into its own folder (dirs[k]; the server makes the folders that aren't there yet). */
    static String upload(Context c, List<Uri> uris, List<String> dirs, Consumer<String> progress) {
        int done = 0, k = -1;
        String err = null, last = "";
        for (Uri u : uris) {
            String folder = dirs.get(++k);
            String[] ns = nameSize(c, u);
            last = ns[0];
            progress.accept("Uploading " + (uris.size() > 1 ? (done + 1) + " of " + uris.size() + ": " : "") + last + "…");
            try (InputStream in = c.getContentResolver().openInputStream(u)) {
                if (in == null) continue;
                JSONObject r = Karu.upload(c, "/phone/files/upload?path=" + enc(folder) + "&name=" + enc(ns[0]),
                        DriveFiles.mime(ns[0]), in, Long.parseLong(ns[1]), 600000);
                last = r.optString("name", last);
                done++;
            } catch (IOException | SecurityException e) {
                err = e.getMessage();
            }
        }
        if (done == uris.size()) return done == 1 ? "Uploaded " + last + "." : "Uploaded " + done + " files.";
        return "Uploaded " + done + " of " + uris.size() + (err != null ? ": " + err : ".");
    }

    /** The shared file's name and size in bytes ("-1" if the app sharing it doesn't say). */
    static String[] nameSize(Context c, Uri u) {
        String name = null, size = "-1";
        try (Cursor q = c.getContentResolver().query(u, new String[]{OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE}, null, null, null)) {
            if (q != null && q.moveToFirst()) {
                name = q.getString(0);
                if (!q.isNull(1)) size = String.valueOf(q.getLong(1));
            }
        } catch (RuntimeException ignored) {}
        if (name == null || name.isEmpty()) name = u.getLastPathSegment() != null ? u.getLastPathSegment() : "file";
        return new String[]{name, size};
    }

    /** Opened copies are kept a day, then the cache makes room again. */
    private void prune() {
        File[] dirs = DriveFiles.dir(a).listFiles();
        long old = System.currentTimeMillis() - 24 * 3600 * 1000L;
        for (int i = 0; dirs != null && i < dirs.length; i++) {
            File[] fs = dirs[i].listFiles();
            for (int k = 0; fs != null && k < fs.length; k++) if (fs[k].lastModified() < old && !fs[k].delete()) fs[k].deleteOnExit();
            String[] left = dirs[i].list();
            if (left != null && left.length == 0 && !dirs[i].delete()) dirs[i].deleteOnExit();
        }
    }

    private static String parent(String p) {
        int i = p.lastIndexOf('/');
        return i <= 0 ? "/" : p.substring(0, i);
    }

    private static String size(long b) {
        if (b < 1024) return b + " B";
        if (b < 1024 * 1024) return String.format(Locale.US, "%.0f KB", b / 1024.0);
        if (b < 1024L * 1024 * 1024) return String.format(Locale.US, "%.1f MB", b / 1048576.0);
        return String.format(Locale.US, "%.1f GB", b / 1073741824.0);
    }

    private static String icon(JSONObject f) {
        if (f.optBoolean("dir")) return "📁";
        String t = DriveFiles.mime(f.optString("name"));
        if (t.startsWith("image/")) return "🖼";
        if (t.startsWith("video/")) return "🎬";
        if (t.startsWith("audio/")) return "🎵";
        if (t.equals("application/pdf")) return "📕";
        if (t.contains("zip") || t.contains("compressed") || t.contains("x-tar")) return "🗜";
        return "📄";
    }

    private static final String[] SHARES = {"private", "home", "all"};
    private static final String[] SHARE_LABEL = {"🔒 Private", "🏠 Home", "🌐 Everyone"};

    private static int shareIndex(JSONObject f) {
        for (int k = 0; k < SHARES.length; k++) if (SHARES[k].equals(f.optString("share"))) return k;
        return 0;
    }

    /** The share button: the next of the three positions, set on the server (POST /phone/files/access). */
    private void nextShare(JSONObject f) {
        String to = SHARES[(shareIndex(f) + 1) % SHARES.length], name = f.optString("name");
        bg(() -> Karu.postJson(a, "/phone/files/access", new JSONObject().put("path", f.optString("path")).put("share", to), 20000), r -> {
            try { f.put("share", r.optString("share", to)); } catch (org.json.JSONException ignored) {}
            adapter.notifyDataSetChanged();
            status.setText(name + ": " + (to.equals("private") ? "only you" : to.equals("home") ? "you and the dashboard" : "everyone") + " can see it");
        }, m -> status.setText(m));
    }

    private static String enc(String s) {
        try { return URLEncoder.encode(s, StandardCharsets.UTF_8.name()); } catch (Exception e) { return ""; }
    }

    private final class Rows extends BaseAdapter {
        @Override public int getCount() { return items.size(); }
        @Override public Object getItem(int i) { return items.get(i); }
        @Override public long getItemId(int i) { return i; }

        @Override
        public View getView(int i, View old, ViewGroup parent) {
            LinearLayout r = Ui.hbox(a);
            r.setPadding(Ui.dp(a, 4), Ui.dp(a, 10), Ui.dp(a, 4), Ui.dp(a, 10));
            JSONObject f = items.get(i);
            TextView ic = Ui.text(a, icon(f), 22, Ui.TEXT);
            ic.setPadding(0, 0, Ui.dp(a, 12), 0);
            r.addView(ic);
            LinearLayout txt = Ui.vbox(a);
            TextView n = Ui.text(a, f.optString("name"), 15, Ui.TEXT);
            n.setSingleLine(true);
            n.setEllipsize(android.text.TextUtils.TruncateAt.MIDDLE);
            txt.addView(n);
            String detail = !query.isEmpty() ? parent(f.optString("path"))
                    : f.optBoolean("dir") ? f.optString("modified") : size(f.optLong("size")) + "  ·  " + f.optString("modified");
            if (!detail.isEmpty()) txt.addView(Ui.text(a, detail, 12, Ui.DIM));
            r.addView(txt, new LinearLayout.LayoutParams(0, -2, 1));
            String owner = f.optString("owner");
            if (f.optBoolean("mine")) {   // yours: the three-position button
                TextView b = Ui.text(a, SHARE_LABEL[shareIndex(f)], 13, Ui.TEXT);
                b.setPadding(Ui.dp(a, 10), Ui.dp(a, 6), Ui.dp(a, 10), Ui.dp(a, 6));
                b.setBackgroundColor(Ui.CARD2);
                b.setOnClickListener(v -> nextShare(f));
                r.addView(b);
            } else if (!owner.isEmpty() && !owner.equals("home")) {   // someone else's, shared with you
                r.addView(Ui.text(a, f.optString("owner_name") + "'s", 12, Ui.DIM));
            }
            return r;
        }
    }
}
