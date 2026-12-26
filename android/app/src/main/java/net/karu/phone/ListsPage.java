package net.karu.phone;

import android.app.AlertDialog;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.inputmethod.EditorInfo;
import android.widget.Button;
import android.widget.EditText;
import android.widget.HorizontalScrollView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Iterator;
import java.util.List;

/**
 * The shared lists (lists.py: shopping, todo, any other) by hand, for when it's noisy or Karu got it wrong.
 * The lists along the top (＋ makes one); Add takes one item or several with commas. Tap an item to tick it off
 * (it stays, struck through, until "Clear ticked"), swipe it sideways to remove it (Undo puts it back), long-press
 * to change its text or move it to another list.
 */
final class ListsPage extends Page {
    private JSONObject lists = new JSONObject();
    private String sel;
    private LinearLayout chips, items, foot;
    private TextView status;
    private Button undo;
    private EditText add;
    private ScrollView sv;
    private String undoText, undoList;

    ListsPage(TalkActivity a) {
        super(a);
        sel = Karu.prefs(a).getString("list_sel", "shopping");
    }

    @Override
    View build() {
        sv = new ScrollView(a);
        LinearLayout root = Ui.vbox(a);
        root.addView(Ui.header(a, "Lists", "↻", v -> load()));

        HorizontalScrollView hs = new HorizontalScrollView(a);
        hs.setHorizontalScrollBarEnabled(false);
        chips = Ui.hbox(a);
        hs.addView(chips);
        root.addView(hs);

        LinearLayout row = Ui.hbox(a);
        row.setPadding(0, Ui.dp(a, 8), 0, 0);
        add = Ui.field(a, "Add…");
        add.setTextSize(18);
        add.setImeOptions(EditorInfo.IME_ACTION_DONE);
        add.setOnEditorActionListener((v, id, e) -> { addItems(); return true; });
        row.addView(add, new LinearLayout.LayoutParams(0, Ui.dp(a, 54), 1));
        Button go = Ui.button(a, "Add", true);
        go.setTextSize(17);
        go.setLayoutParams(new LinearLayout.LayoutParams(Ui.dp(a, 84), Ui.dp(a, 54)));
        ((LinearLayout.LayoutParams) go.getLayoutParams()).setMargins(Ui.dp(a, 8), 0, 0, 0);
        go.setOnClickListener(v -> addItems());
        row.addView(go);
        root.addView(row);

        LinearLayout st = Ui.hbox(a);
        status = Ui.text(a, "", 14, Ui.DIM);
        status.setPadding(Ui.dp(a, 4), Ui.dp(a, 6), 0, Ui.dp(a, 2));
        st.addView(status, new LinearLayout.LayoutParams(0, -2, 1));
        undo = Ui.button(a, "Undo", false);
        undo.setVisibility(View.GONE);
        undo.setOnClickListener(v -> undoRemove());
        st.addView(undo);
        root.addView(st);

        items = Ui.card(a);
        items.setPadding(Ui.dp(a, 8), Ui.dp(a, 6), Ui.dp(a, 8), Ui.dp(a, 6));
        root.addView(items);
        foot = Ui.hbox(a);
        foot.setGravity(Gravity.CENTER_HORIZONTAL);
        root.addView(foot);
        TextView hint = Ui.text(a, "Tap: tick off · swipe sideways: remove · hold: change or move", 12, Ui.DIM);
        hint.setGravity(Gravity.CENTER);
        hint.setPadding(0, Ui.dp(a, 10), 0, Ui.dp(a, 16));
        root.addView(hint);
        sv.addView(root);
        return sv;
    }

    @Override
    void shown() { render(); load(); }

    @Override
    void open(JSONObject args) {
        String l = args.optString("list");
        if (!l.isEmpty()) select(l);
    }

    // ---------------- server ----------------

    private static String enc(String s) {
        try { return URLEncoder.encode(s, "UTF-8").replace("+", "%20"); } catch (Exception e) { return s; }
    }

    private String path(String list) { return "/lists/" + enc(list); }

    private void load() {
        bg(() -> Karu.getJson(a, "/lists"), r -> {
            lists = r.optJSONObject("lists") != null ? r.optJSONObject("lists") : new JSONObject();
            render();
        }, m -> status.setText(m));
    }

    interface Call { byte[] run() throws Exception; }

    /** A change, then the lists again; say (may be null) is shown when it worked. */
    private void change(Call c, String say) {
        bg(c::run, r -> { if (say != null) say(say); load(); }, m -> { status.setText(m); load(); });
    }

    private byte[] send(String method, String p, JSONObject body) throws Exception {
        return Karu.request(a, method, p, "application/json",
                body == null ? null : body.toString().getBytes(StandardCharsets.UTF_8), 15000);
    }

    private void say(String s) { status.setText(s); undo.setVisibility(View.GONE); }

    private void addItems() {
        String t = add.getText().toString().trim();
        if (t.isEmpty()) return;
        JSONArray its = new JSONArray();
        for (String x : t.split("\\s*,\\s*")) if (!x.isEmpty()) its.put(x);
        add.setText("");
        String list = sel;
        bg(() -> Karu.parse(send("POST", path(list) + "/items", new JSONObject().put("items", its).put("by", "app"))), r -> {
            JSONArray got = r.optJSONArray("added");
            say(got != null && got.length() > 0 ? "Added " + join(got) + "." : "Already on the list.");
            load();
        }, m -> { status.setText(m); add.setText(t); });
    }

    private static String join(JSONArray a) {
        StringBuilder b = new StringBuilder();
        for (int i = 0; i < a.length(); i++) b.append(i == 0 ? "" : i == a.length() - 1 ? " and " : ", ").append(a.optString(i));
        return b.toString();
    }

    private void tick(JSONObject it) {
        boolean done = !it.optBoolean("done");
        try { it.put("done", done); } catch (Exception ignored) {}
        render();   // at once; the server's answer follows
        change(() -> send("PATCH", path(sel) + "/items/" + it.optInt("id"), new JSONObject().put("done", done)), null);
    }

    private void remove(JSONObject it) {
        undoText = it.optString("text");
        undoList = sel;
        JSONArray cur = lists.optJSONArray(sel);
        for (int i = 0; cur != null && i < cur.length(); i++) if (cur.optJSONObject(i).optInt("id") == it.optInt("id")) { cur.remove(i); break; }
        render();
        bg(() -> send("DELETE", path(sel) + "/items/" + it.optInt("id"), null), r -> {
            status.setText("Removed " + undoText + ".");
            undo.setVisibility(View.VISIBLE);
            load();
        }, m -> { status.setText(m); load(); });
    }

    private void undoRemove() {
        if (undoText == null) return;
        String t = undoText, l = undoList;
        undoText = null;
        change(() -> send("POST", path(l) + "/items", new JSONObject().put("items", new JSONArray().put(t)).put("by", "app")), "Put " + t + " back.");
    }

    private void select(String l) {
        sel = l;
        Karu.prefs(a).edit().putString("list_sel", l).apply();
        add.setHint("Add to " + l + "…");
        render();
    }

    // ---------------- dialogs ----------------

    private EditText dialogField(String text, String hint) {
        EditText e = new EditText(a);   // the dialog's own colours (light or dark, as the phone is set)
        e.setHint(hint);
        e.setSingleLine(true);
        e.setTextSize(18);
        e.setText(text);
        e.setSelection(e.getText().length());
        return e;
    }

    private LinearLayout padded(View v) {
        LinearLayout box = Ui.vbox(a);
        int p = Ui.dp(a, 20);
        box.setPadding(p, Ui.dp(a, 8), p, 0);
        box.addView(v);
        return box;
    }

    private void itemMenu(JSONObject it) {
        List<String> others = new ArrayList<>();
        for (Iterator<String> k = lists.keys(); k.hasNext(); ) { String n = k.next(); if (!n.equals(sel)) others.add(n); }
        String[] what = {"Change the text", "Move to another list", it.optBoolean("done") ? "Untick" : "Tick off", "Remove"};
        new AlertDialog.Builder(a).setTitle(it.optString("text")).setItems(what, (d, w) -> {
            if (w == 0) {
                EditText e = dialogField(it.optString("text"), "Item");
                new AlertDialog.Builder(a).setTitle("Change").setView(padded(e))
                        .setPositiveButton("Save", (d2, w2) -> {
                            String t = e.getText().toString().trim();
                            if (!t.isEmpty()) change(() -> send("PATCH", path(sel) + "/items/" + it.optInt("id"), new JSONObject().put("text", t)), "Changed it to " + t + ".");
                        })
                        .setNegativeButton("Cancel", null).show();
            } else if (w == 1) {
                others.add("A new list…");
                new AlertDialog.Builder(a).setTitle("Move " + it.optString("text") + " to").setItems(others.toArray(new String[0]), (d2, w2) -> {
                    if (w2 == others.size() - 1) askName("Move to a new list", "", n -> moveTo(it, n));
                    else moveTo(it, others.get(w2));
                }).show();
            } else if (w == 2) tick(it);
            else remove(it);
        }).show();
    }

    private void moveTo(JSONObject it, String list) {
        change(() -> send("PATCH", path(sel) + "/items/" + it.optInt("id"), new JSONObject().put("list", list)),
                "Moved " + it.optString("text") + " to " + list + ".");
    }

    interface Named { void with(String name); }

    private void askName(String title, String now, Named then) {
        EditText e = dialogField(now, "Name");
        new AlertDialog.Builder(a).setTitle(title).setView(padded(e))
                .setPositiveButton("OK", (d, w) -> { String n = e.getText().toString().trim(); if (!n.isEmpty()) then.with(n); })
                .setNegativeButton("Cancel", null).show();
    }

    private void newList() {
        askName("New list", "", n -> bg(() -> Karu.parse(send("POST", path(n), null)), r -> {
            select(r.optString("list", n));
            say(r.optBoolean("created") ? "Made the " + sel + " list." : "There's already a " + sel + " list.");
            load();
        }, m -> status.setText(m)));
    }

    // ---------------- drawing ----------------

    private void render() {
        if (chips == null) return;
        List<String> names = new ArrayList<>();
        for (Iterator<String> k = lists.keys(); k.hasNext(); ) names.add(k.next());
        names.sort((x, y) -> rank(x) != rank(y) ? rank(x) - rank(y) : x.compareTo(y));
        if (!names.isEmpty() && !names.contains(sel)) sel = names.get(0);
        add.setHint("Add to " + sel + "…");

        chips.removeAllViews();
        for (String n : names) {
            JSONArray its = lists.optJSONArray(n);
            int open = 0;
            for (int i = 0; its != null && i < its.length(); i++) if (!its.optJSONObject(i).optBoolean("done")) open++;
            boolean on = n.equals(sel);
            Button b = Ui.button(a, icon(n) + " " + n + (open > 0 ? "  " + open : ""), on);
            b.setTextSize(16);
            b.getLayoutParams().height = Ui.dp(a, 48);
            b.setOnClickListener(v -> select(n));
            chips.addView(b);
        }
        Button plus = Ui.button(a, "＋ New", false);
        plus.getLayoutParams().height = Ui.dp(a, 48);
        plus.setOnClickListener(v -> newList());
        chips.addView(plus);

        items.removeAllViews();
        JSONArray its = lists.optJSONArray(sel);
        List<JSONObject> open = new ArrayList<>(), done = new ArrayList<>();
        for (int i = 0; its != null && i < its.length(); i++) (its.optJSONObject(i).optBoolean("done") ? done : open).add(its.optJSONObject(i));
        if (open.isEmpty() && done.isEmpty()) {
            TextView none = Ui.text(a, "Nothing on the " + sel + " list.", 16, Ui.DIM);
            none.setPadding(Ui.dp(a, 8), Ui.dp(a, 14), 0, Ui.dp(a, 14));
            items.addView(none);
        }
        for (JSONObject it : open) items.addView(itemRow(it));
        for (JSONObject it : done) items.addView(itemRow(it));

        foot.removeAllViews();
        if (!done.isEmpty()) {
            Button c = Ui.button(a, "Clear ticked (" + done.size() + ")", true);
            c.setOnClickListener(v -> change(() -> send("DELETE", path(sel) + "/done", null), "Cleared the ticked ones."));
            foot.addView(c);
        }
        Button rn = Ui.button(a, "Rename", false);
        rn.setOnClickListener(v -> askName("Rename the " + sel + " list", sel, n -> {
            String old = sel;
            bg(() -> Karu.parse(send("PATCH", path(old), new JSONObject().put("name", n))), r -> { select(r.optString("list", n)); say("Renamed it " + sel + "."); load(); },
                    m -> status.setText(m));
        }));
        foot.addView(rn);
        Button del = Ui.button(a, "Delete list", false);
        del.setTextColor(Ui.RED);
        del.setOnClickListener(v -> {
            int n = open.size() + done.size();
            String l = sel;
            new AlertDialog.Builder(a).setMessage("Delete the " + l + " list" + (n > 0 ? " and its " + n + " item" + (n == 1 ? "" : "s") : "") + "?")
                    .setPositiveButton("Delete", (d, w) -> change(() -> send("DELETE", path(l), null), "Deleted the " + l + " list."))
                    .setNegativeButton("Keep", null).show();
        });
        foot.addView(del);
    }

    private static int rank(String n) { return n.equals("shopping") ? 0 : n.equals("todo") ? 1 : 2; }

    private static String icon(String n) { return n.equals("shopping") ? "🛒" : n.equals("todo") ? "✅" : "📝"; }

    /** A big row: a round tick and the text. Tap ticks, a sideways swipe removes, a long press opens the menu. */
    private View itemRow(JSONObject it) {
        boolean done = it.optBoolean("done");
        LinearLayout r = Ui.hbox(a);
        r.setPadding(Ui.dp(a, 8), Ui.dp(a, 12), Ui.dp(a, 8), Ui.dp(a, 12));
        r.setMinimumHeight(Ui.dp(a, 56));
        r.setBackground(Ui.touch(a, null, 14));
        TextView box = Ui.text(a, done ? "✓" : "", 18, Ui.BG);
        box.setGravity(Gravity.CENTER);
        android.graphics.drawable.GradientDrawable g = Ui.round(a, done ? Ui.GREEN : 0, 15);
        g.setStroke(Ui.dp(a, 2), done ? Ui.GREEN : Ui.DIM);
        box.setBackground(g);
        r.addView(box, new LinearLayout.LayoutParams(Ui.dp(a, 30), Ui.dp(a, 30)));
        TextView t = Ui.text(a, it.optString("text"), 18, done ? Ui.DIM : Ui.TEXT);
        if (done) t.setPaintFlags(t.getPaintFlags() | android.graphics.Paint.STRIKE_THRU_TEXT_FLAG);
        t.setPadding(Ui.dp(a, 14), 0, 0, 0);
        r.addView(t, new LinearLayout.LayoutParams(0, -2, 1));
        r.setOnClickListener(v -> tick(it));
        r.setOnLongClickListener(v -> { itemMenu(it); return true; });
        r.setOnTouchListener(new Swipe(it));
        return r;
    }

    /** Drags the row sideways; past a third of its width it goes and the item is removed. Taps and long presses
     *  still reach the row; the list scrolls as usual until the finger clearly moves sideways. */
    private final class Swipe implements View.OnTouchListener {
        private final JSONObject it;
        private float x0, y0;
        private boolean dragging;

        Swipe(JSONObject it) { this.it = it; }

        @Override
        public boolean onTouch(View v, MotionEvent e) {
            switch (e.getActionMasked()) {
                case MotionEvent.ACTION_DOWN:
                    x0 = e.getRawX(); y0 = e.getRawY(); dragging = false;
                    return false;
                case MotionEvent.ACTION_MOVE:
                    float dx = e.getRawX() - x0, dy = e.getRawY() - y0;
                    if (!dragging && Math.abs(dx) > Ui.dp(a, 24) && Math.abs(dx) > 2 * Math.abs(dy)) {
                        dragging = true;
                        v.getParent().requestDisallowInterceptTouchEvent(true);
                        v.cancelLongPress();
                        v.setPressed(false);
                    }
                    if (dragging) {
                        v.setTranslationX(dx);
                        v.setAlpha(Math.max(0.2f, 1 - Math.abs(dx) / v.getWidth()));
                        return true;
                    }
                    return false;
                case MotionEvent.ACTION_UP:
                case MotionEvent.ACTION_CANCEL:
                    if (!dragging) return false;
                    dragging = false;
                    float d = e.getRawX() - x0;
                    if (e.getActionMasked() == MotionEvent.ACTION_UP && Math.abs(d) > v.getWidth() / 3f) {
                        v.animate().translationX(Math.signum(d) * v.getWidth()).alpha(0).setDuration(150).withEndAction(() -> remove(it)).start();
                    } else {
                        v.animate().translationX(0).alpha(1).setDuration(150).start();
                    }
                    return true;
            }
            return false;
        }
    }
}
