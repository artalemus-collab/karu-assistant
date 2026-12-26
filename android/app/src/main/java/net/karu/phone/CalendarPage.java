package net.karu.phone;

import android.app.AlertDialog;
import android.content.Context;
import android.graphics.drawable.GradientDrawable;
import android.view.GestureDetector;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.inputmethod.EditorInfo;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.nio.charset.StandardCharsets;
import java.time.DayOfWeek;
import java.time.LocalDate;
import java.time.LocalTime;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/**
 * Karu's household calendar and the phone's together (/phone/calendar), as a month grid, a week or a day's
 * timeline (the switch at the top, remembered). Swipe sideways or use ‹ › to move; the title goes back to today.
 * "Add" takes the same words as voice ("dentist friday 3pm") and puts it in both; "＋ Pick day and time" asks for each
 * by hand (Karu's calendar only). A tap on one of Karu's events changes or removes it (a long press removes it).
 * Below, the batch reminders (kombucha): where each stands, "Made it today", "Stop".
 */
final class CalendarPage extends Page {
    private static final String MONTH = "month", WEEK = "week", DAY = "day";
    private static final ZoneId TZ = ZoneId.systemDefault();
    private static final int HOUR_DP = 56, GUTTER_DP = 48;

    private String mode, before;   // before: the view a day was opened from, for Back
    private LocalDate focus, today = LocalDate.now(TZ);
    private final Map<LocalDate, List<JSONObject>> byDay = new HashMap<>();
    private int gen;

    private ScrollView sv;
    private LinearLayout body;
    private TextView status, titleView;
    private final TextView[] tabs = new TextView[3];
    private EditText add;
    private LinearLayout batches;

    CalendarPage(TalkActivity a) {
        super(a);
        mode = Karu.prefs(a).getString("cal_view", MONTH);
        focus = today;
    }

    @Override
    View build() {
        sv = new ScrollView(a);
        LinearLayout root = new Swipe(a, this::move);
        root.setOrientation(LinearLayout.VERTICAL);
        root.addView(Ui.header(a, "Calendar", "↻", v -> load()));

        LinearLayout row = Ui.hbox(a);
        add = Ui.field(a, "Add: dentist Friday 3pm");
        add.setImeOptions(EditorInfo.IME_ACTION_DONE);
        add.setOnEditorActionListener((v, id, e) -> { addEvent(); return true; });
        row.addView(add, new LinearLayout.LayoutParams(0, -2, 1));
        Button go = Ui.button(a, "Add", true);
        go.setOnClickListener(v -> addEvent());
        row.addView(go);
        root.addView(row);
        Button form = Ui.button(a, "＋ Pick day and time", false);
        form.setTextSize(16);
        form.setLayoutParams(new LinearLayout.LayoutParams(-1, Ui.dp(a, 50)));
        form.setOnClickListener(v -> eventForm(null));
        root.addView(form);
        status = Ui.text(a, "", 14, Ui.DIM);
        status.setPadding(Ui.dp(a, 4), Ui.dp(a, 4), 0, 0);
        root.addView(status);

        root.addView(switcher());
        root.addView(navigator());
        body = Ui.vbox(a);
        root.addView(body);
        batches = Ui.vbox(a);
        root.addView(batches);
        TextView key = Ui.text(a, "● Karu's calendar (on the dashboard)   ● your phone's", 12, Ui.DIM);
        key.setPadding(Ui.dp(a, 4), Ui.dp(a, 8), 0, Ui.dp(a, 8));
        root.addView(key);
        sv.addView(root);
        return sv;
    }

    @Override
    void shown() {
        LocalDate now = LocalDate.now(TZ);
        if (!now.equals(today)) { today = now; focus = now; }   // opened again on another day
        render();
        load();
    }

    @Override
    boolean back() {
        if (!DAY.equals(mode) || before == null) return false;
        setMode(before);
        return true;
    }

    // ---------------- top: Month · Week · Day, and ‹ title › ----------------

    private View switcher() {
        LinearLayout seg = Ui.hbox(a);
        seg.setBackground(Ui.glass(a, 22));
        int p = Ui.dp(a, 4);
        seg.setPadding(p, p, p, p);
        String[][] all = {{MONTH, "Month"}, {WEEK, "Week"}, {DAY, "Day"}};
        for (int i = 0; i < 3; i++) {
            String m = all[i][0];
            TextView t = Ui.text(a, all[i][1], 14, Ui.TEXT);
            t.setTypeface(Ui.MEDIUM);
            t.setGravity(Gravity.CENTER);
            t.setOnClickListener(v -> { before = null; setMode(m); });
            seg.addView(t, new LinearLayout.LayoutParams(0, Ui.dp(a, 36), 1));
            tabs[i] = t;
        }
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
        lp.setMargins(0, Ui.dp(a, 10), 0, Ui.dp(a, 4));
        seg.setLayoutParams(lp);
        return seg;
    }

    private View navigator() {
        LinearLayout nav = Ui.hbox(a);
        nav.setPadding(0, Ui.dp(a, 4), 0, Ui.dp(a, 4));
        nav.addView(Ui.iconButton(a, "‹", v -> move(-1)));
        titleView = Ui.text(a, "", 18, Ui.TEXT);
        titleView.setTypeface(Ui.BOLD);
        titleView.setGravity(Gravity.CENTER);
        titleView.setBackground(Ui.touch(a, null, 16));
        titleView.setPadding(0, Ui.dp(a, 8), 0, Ui.dp(a, 8));
        titleView.setOnClickListener(v -> { focus = today; render(); load(); });
        nav.addView(titleView, new LinearLayout.LayoutParams(0, -2, 1));
        nav.addView(Ui.iconButton(a, "›", v -> move(1)));
        return nav;
    }

    private void setMode(String m) {
        mode = m;
        if (!DAY.equals(m)) Karu.prefs(a).edit().putString("cal_view", m).apply();
        render();
        load();
        sv.post(() -> { if (!DAY.equals(mode)) sv.smoothScrollTo(0, 0); });
    }

    private void move(int dir) {
        switch (mode) {
            case MONTH:
                LocalDate first = focus.withDayOfMonth(1).plusMonths(dir);
                focus = first.getMonth() == today.getMonth() && first.getYear() == today.getYear() ? today : first;
                break;
            case WEEK: focus = focus.plusWeeks(dir); break;
            default: focus = focus.plusDays(dir);
        }
        render();
        load();
    }

    // ---------------- data ----------------

    private LocalDate rangeStart() {
        switch (mode) {
            case MONTH: return monday(focus.withDayOfMonth(1));
            case WEEK: return monday(focus);
            default: return focus;
        }
    }

    private int rangeDays() {
        return MONTH.equals(mode) ? 42 : WEEK.equals(mode) ? 7 : 1;
    }

    private static LocalDate monday(LocalDate d) { return d.minusDays(d.getDayOfWeek().getValue() - 1); }

    private void load() {
        bg(() -> Karu.getJson(a, "/reminders"), this::showBatches, null);
        int g = ++gen;
        LocalDate start = rangeStart();
        int days = rangeDays();
        bg(() -> Karu.getJson(a, "/phone/calendar?start=" + start + "&days=" + days), r -> {
            if (g != gen) return;   // moved on meanwhile
            today = LocalDate.parse(r.optString("today", today.toString()));
            for (int i = 0; i < days; i++) byDay.remove(start.plusDays(i));
            JSONArray evs = r.optJSONArray("events");
            for (int i = 0; evs != null && i < evs.length(); i++) {
                JSONObject e = evs.optJSONObject(i);
                byDay.computeIfAbsent(LocalDate.parse(e.optString("day")), k -> new ArrayList<>()).add(e);
            }
            render();
        }, m -> { if (g == gen) status.setText(m); });
    }

    private List<JSONObject> on(LocalDate d) {
        List<JSONObject> l = byDay.get(d);
        return l != null ? l : new ArrayList<>();
    }

    private void addEvent() {
        String t = add.getText().toString().trim();
        if (t.isEmpty()) return;
        status.setText("Adding…");
        bg(() -> Karu.parse(Karu.request(a, "POST", "/phone/talk", "application/json",
                        new JSONObject().put("text", "add " + t + " to the calendar").toString().getBytes(StandardCharsets.UTF_8), 60000)),
                r -> {
                    status.setText(r.optString("reply"));
                    JSONObject act = r.optJSONObject("action");
                    if (act != null) {
                        String problem = Actions.run(a, act);
                        if (problem != null) status.setText(r.optString("reply") + "\n" + problem);
                    }
                    if (r.optString("reply").startsWith("Added")) add.setText("");
                    body.postDelayed(this::load, 1500);
                }, m -> status.setText(m));
    }

    private void remove(JSONObject e) {
        new AlertDialog.Builder(a).setMessage("Remove “" + e.optString("title") + "” from Karu's calendar"
                        + (e.optString("repeat").isEmpty() ? "?" : " (every time it repeats)?"))
                .setPositiveButton("Remove", (d, w) -> bg(() -> Karu.request(a, "DELETE", "/agenda/" + e.optInt("id"), null, null, 15000),
                        ok -> load(), m -> status.setText(m)))
                .setNegativeButton("Keep", null).show();
    }

    // ---------------- by hand: the form, and the batch reminders ----------------

    private static final String[] REPEAT = {"", "weekly", "monthly", "yearly"},
            REPEAT_SAY = {"Once", "Every week", "Every month", "Every year"};

    /** Add (e null) or change one of Karu's events: what, the day, a time or all day, how often. */
    private void eventForm(JSONObject e) {
        LinearLayout box = Ui.vbox(a);
        int p = Ui.dp(a, 20);
        box.setPadding(p, Ui.dp(a, 8), p, 0);
        EditText what = new EditText(a);   // the dialog's own colours
        what.setHint("What? (dentist)");
        what.setSingleLine(true);
        what.setTextSize(18);
        box.addView(what);
        LocalDate[] day = {e != null ? LocalDate.parse(e.optString("start", e.optString("day"))) : focus.isBefore(today) ? today : focus};
        String[] time = {e != null && !e.isNull("time") ? e.optString("time") : null};
        int[] rep = {0};
        if (e != null) {
            what.setText(e.optString("title"));
            for (int i = 0; i < REPEAT.length; i++) if (REPEAT[i].equals(e.optString("repeat"))) rep[0] = i;
        }
        Button dayB = new Button(a), timeB = new Button(a), repB = new Button(a);
        for (Button b : new Button[]{dayB, timeB, repB}) {
            b.setAllCaps(false);
            b.setTextSize(17);
            box.addView(b, new LinearLayout.LayoutParams(-1, Ui.dp(a, 56)));
        }
        Runnable paint = () -> {
            dayB.setText("📅  " + dayName(day[0], today));
            timeB.setText("🕒  " + (time[0] == null ? "All day (tap for a time)" : time[0]));
            repB.setText("🔁  " + REPEAT_SAY[rep[0]]);
        };
        paint.run();
        dayB.setOnClickListener(v -> new android.app.DatePickerDialog(a, (dp, y, m, d) -> { day[0] = LocalDate.of(y, m + 1, d); paint.run(); },
                day[0].getYear(), day[0].getMonthValue() - 1, day[0].getDayOfMonth()).show());
        timeB.setOnClickListener(v -> {
            int h = time[0] == null ? 9 : Integer.parseInt(time[0].substring(0, 2)), mi = time[0] == null ? 0 : Integer.parseInt(time[0].substring(3, 5));
            android.app.TimePickerDialog t = new android.app.TimePickerDialog(a, (tp, hh, mm) -> {
                time[0] = String.format(Locale.ROOT, "%02d:%02d", hh, mm); paint.run(); }, h, mi, true);
            t.setButton(android.content.DialogInterface.BUTTON_NEUTRAL, "All day", (d, w) -> { time[0] = null; paint.run(); });
            t.show();
        });
        repB.setOnClickListener(v -> { rep[0] = (rep[0] + 1) % REPEAT.length; paint.run(); });
        AlertDialog.Builder b = new AlertDialog.Builder(a).setTitle(e == null ? "Add to Karu's calendar" : "Change").setView(box)
                .setPositiveButton(e == null ? "Add" : "Save", (d, w) -> {
                    String t = what.getText().toString().trim();
                    if (t.isEmpty()) { status.setText("Type what it is first."); return; }
                    status.setText(e == null ? "Adding…" : "Saving…");
                    bg(() -> {
                        JSONObject body = new JSONObject().put("title", t).put("day", day[0].toString())
                                .put("time", time[0] == null ? JSONObject.NULL : time[0]).put("repeat", REPEAT[rep[0]]).put("by", "app");
                        return Karu.parse(Karu.request(a, e == null ? "POST" : "PATCH", e == null ? "/agenda" : "/agenda/" + e.optInt("id"),
                                "application/json", body.toString().getBytes(StandardCharsets.UTF_8), 15000));
                    }, r -> { status.setText(r.optString("say")); focus = day[0]; render(); load(); }, m -> status.setText(m));
                })
                .setNegativeButton("Cancel", null);
        if (e != null) b.setNeutralButton("Remove", (d, w) -> remove(e));
        b.show();
        if (e == null) what.requestFocus();
    }

    private void showBatches(JSONObject r) {
        batches.removeAllViews();
        JSONArray all = r.optJSONArray("reminders");
        for (int i = 0; all != null && i < all.length(); i++) {
            JSONObject b = all.optJSONObject(i);
            String n = b.optString("name"), key = b.optString("key");
            LinearLayout card = Ui.card(a);
            DateTimeFormatter f = DateTimeFormatter.ofPattern("EEE d MMM", Locale.UK);
            String st = b.isNull("started") ? "No " + n + " batch going."
                    : n.substring(0, 1).toUpperCase(Locale.UK) + n.substring(1) + ": started " + LocalDate.parse(b.optString("started")).format(f)
                    + (b.optBoolean("due") ? ", ready now." : ", ready " + LocalDate.parse(b.optString("due_on")).format(f) + ".");
            card.addView(Ui.text(a, "🍵  " + st, 15, Ui.TEXT));
            LinearLayout btns = Ui.hbox(a);
            Button made = Ui.button(a, "Made it today", true);
            made.setOnClickListener(v -> batch(key, "made"));
            btns.addView(made);
            if (!b.isNull("started")) {
                Button stop = Ui.button(a, "Stop", false);
                stop.setOnClickListener(v -> new AlertDialog.Builder(a).setMessage("No " + n + " batch going: stop the reminders?")
                        .setPositiveButton("Stop", (d, w) -> batch(key, "stop")).setNegativeButton("Keep", null).show());
                btns.addView(stop);
            }
            card.addView(btns);
            batches.addView(card);
        }
    }

    private void batch(String key, String action) {
        bg(() -> Karu.parse(Karu.request(a, "POST", "/reminders/" + key, "application/json",
                        new JSONObject().put("action", action).put("by", "app").toString().getBytes(StandardCharsets.UTF_8), 15000)),
                r -> { status.setText(r.optString("say")); load(); }, m -> status.setText(m));
    }

    private static boolean karu(JSONObject e) { return !"phone".equals(e.optString("kind")); }

    private static int color(JSONObject e) { return karu(e) ? Ui.ACCENT : Ui.BLUE; }

    /** A line in a list: dot, title, time; a tap changes one of Karu's, a long press removes it. */
    private View eventRow(JSONObject e) {
        String time = e.isNull("time") ? "all day" : e.optString("time") + (e.has("end") ? "–" + e.optString("end") : "");
        LinearLayout row = Ui.row(a, color(e), e.optString("title"), time);
        row.setMinimumHeight(Ui.dp(a, 48));
        if (karu(e) && !e.isNull("id")) {
            row.setOnClickListener(v -> eventForm(e));
            row.setOnLongClickListener(v -> { remove(e); return true; });
        }
        return row;
    }

    // ---------------- drawing ----------------

    private void render() {
        if (body == null) return;
        for (int i = 0; i < 3; i++) {
            boolean on = new String[]{MONTH, WEEK, DAY}[i].equals(mode);
            tabs[i].setBackground(on ? Ui.gold(a, 18) : Ui.touch(a, null, 18));
            tabs[i].setTextColor(on ? Ui.BG : Ui.TEXT);
        }
        body.removeAllViews();
        switch (mode) {
            case MONTH: titleView.setText(focus.format(DateTimeFormatter.ofPattern("MMMM yyyy", Locale.UK))); month(); break;
            case WEEK: titleView.setText(weekTitle()); week(); break;
            default: titleView.setText(dayName(focus, today)); day();
        }
    }

    private String weekTitle() {
        LocalDate s = monday(focus), e = s.plusDays(6);
        String tail = e.getYear() == today.getYear() ? "" : " " + e.getYear();
        if (s.getMonth() == e.getMonth()) return s.getDayOfMonth() + " – " + e.format(DateTimeFormatter.ofPattern("d MMMM", Locale.UK)) + tail;
        return s.format(DateTimeFormatter.ofPattern("d MMM", Locale.UK)) + " – " + e.format(DateTimeFormatter.ofPattern("d MMM", Locale.UK)) + tail;
    }

    private void month() {
        LinearLayout card = Ui.card(a);
        card.setPadding(Ui.dp(a, 6), Ui.dp(a, 10), Ui.dp(a, 6), Ui.dp(a, 8));
        LinearLayout names = Ui.hbox(a);
        for (String n : new String[]{"M", "T", "W", "T", "F", "S", "S"}) {
            TextView t = Ui.text(a, n, 11, Ui.DIM);
            t.setGravity(Gravity.CENTER);
            t.setTypeface(Ui.MEDIUM);
            names.addView(t, new LinearLayout.LayoutParams(0, -2, 1));
        }
        names.setPadding(0, 0, 0, Ui.dp(a, 6));
        card.addView(names);

        LocalDate first = focus.withDayOfMonth(1), start = monday(first);
        int weeks = (int) Math.ceil((first.getDayOfWeek().getValue() - 1 + first.lengthOfMonth()) / 7.0);
        for (int w = 0; w < weeks; w++) {
            LinearLayout line = Ui.hbox(a);
            for (int d = 0; d < 7; d++) line.addView(cell(start.plusDays(w * 7L + d)), new LinearLayout.LayoutParams(0, Ui.dp(a, 54), 1));
            card.addView(line);
        }
        body.addView(card);

        body.addView(Ui.heading(a, dayName(focus, today)));
        LinearLayout list = Ui.card(a);
        List<JSONObject> evs = on(focus);
        if (evs.isEmpty()) list.addView(Ui.text(a, "Nothing on this day.", 15, Ui.DIM));
        for (JSONObject e : evs) list.addView(eventRow(e));
        body.addView(list);
    }

    private View cell(LocalDate d) {
        LinearLayout c = Ui.vbox(a);
        c.setGravity(Gravity.CENTER_HORIZONTAL);
        c.setPadding(0, Ui.dp(a, 5), 0, 0);
        boolean sel = d.equals(focus), inMonth = d.getMonth() == focus.getMonth();
        c.setBackground(Ui.touch(a, sel ? Ui.round(a, Ui.CARD2, 14) : null, 14));
        TextView n = Ui.text(a, String.valueOf(d.getDayOfMonth()), 14, d.equals(today) ? Ui.BG : Ui.TEXT);
        n.setGravity(Gravity.CENTER);
        if (d.equals(today)) { n.setBackground(Ui.gold(a, 14)); n.setTypeface(Ui.BOLD); }
        else if (sel) n.setTypeface(Ui.BOLD);
        c.addView(n, new LinearLayout.LayoutParams(Ui.dp(a, 28), Ui.dp(a, 28)));
        LinearLayout dots = Ui.hbox(a);
        dots.setGravity(Gravity.CENTER);
        List<JSONObject> evs = on(d);
        for (int i = 0; i < Math.min(3, evs.size()); i++) {
            View dot = new View(a);
            dot.setBackground(Ui.round(a, color(evs.get(i)), 3));
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(Ui.dp(a, 5), Ui.dp(a, 5));
            lp.setMargins(Ui.dp(a, 1.5f), Ui.dp(a, 4), Ui.dp(a, 1.5f), 0);
            dots.addView(dot, lp);
        }
        c.addView(dots);
        if (!inMonth) c.setAlpha(0.35f);
        c.setOnClickListener(v -> {
            if (d.equals(focus)) { before = MONTH; setMode(DAY); return; }   // a second tap opens the day
            boolean other = d.getMonth() != focus.getMonth();
            focus = d;
            render();
            if (other) load();
        });
        return c;
    }

    private void week() {
        LocalDate s = monday(focus);
        for (int i = 0; i < 7; i++) {
            LocalDate d = s.plusDays(i);
            LinearLayout card = Ui.card(a);
            card.setOrientation(LinearLayout.HORIZONTAL);
            card.setPadding(Ui.dp(a, 12), Ui.dp(a, 8), Ui.dp(a, 14), Ui.dp(a, 8));
            boolean isToday = d.equals(today);
            card.setBackground(Ui.touch(a, isToday ? todayGlass() : Ui.glass(a, 24), 24));

            LinearLayout when = Ui.vbox(a);
            when.setGravity(Gravity.CENTER_HORIZONTAL);
            TextView wd = Ui.text(a, d.format(DateTimeFormatter.ofPattern("EEE", Locale.UK)).toUpperCase(Locale.UK), 11, isToday ? Ui.ACCENT : Ui.DIM);
            wd.setTypeface(Ui.MEDIUM);
            when.addView(wd);
            TextView num = Ui.text(a, String.valueOf(d.getDayOfMonth()), 22, Ui.TEXT);
            num.setTypeface(Ui.BOLD);
            when.addView(num);
            card.addView(when, new LinearLayout.LayoutParams(Ui.dp(a, 48), -2));

            LinearLayout list = Ui.vbox(a);
            list.setPadding(Ui.dp(a, 8), 0, 0, 0);
            List<JSONObject> evs = on(d);
            if (evs.isEmpty()) {
                TextView none = Ui.text(a, "—", 15, Ui.DIM);
                none.setPadding(Ui.dp(a, 2), Ui.dp(a, 9), 0, Ui.dp(a, 9));
                list.addView(none);
            }
            for (JSONObject e : evs) list.addView(eventRow(e));
            card.addView(list, new LinearLayout.LayoutParams(0, -2, 1));
            card.setOnClickListener(v -> { focus = d; before = WEEK; setMode(DAY); });
            body.addView(card);
        }
    }

    private GradientDrawable todayGlass() {
        GradientDrawable g = Ui.glass(a, 24);
        g.setStroke(Ui.dp(a, 1.5f), 0x99FFD54A);
        return g;
    }

    private void day() {
        List<JSONObject> allDay = new ArrayList<>(), timed = new ArrayList<>();
        for (JSONObject e : on(focus)) (e.isNull("time") ? allDay : timed).add(e);
        if (!allDay.isEmpty()) {
            LinearLayout card = Ui.card(a);
            for (JSONObject e : allDay) card.addView(eventRow(e));
            body.addView(card);
        }

        int hour = Ui.dp(a, HOUR_DP), gutter = Ui.dp(a, GUTTER_DP);
        FrameLayout line = new FrameLayout(a);
        line.setLayoutParams(new LinearLayout.LayoutParams(-1, hour * 24 + Ui.dp(a, 12)));
        int top = Ui.dp(a, 6);
        for (int h = 0; h < 24; h++) {
            TextView t = Ui.text(a, String.format(Locale.UK, "%02d:00", h), 11, Ui.DIM);
            FrameLayout.LayoutParams tl = new FrameLayout.LayoutParams(gutter, -2);
            tl.topMargin = top + h * hour - Ui.dp(a, 7);
            line.addView(t, tl);
            View rule = new View(a);
            rule.setBackgroundColor(0x1FFFFFFF);
            FrameLayout.LayoutParams rl = new FrameLayout.LayoutParams(-1, Math.max(1, Ui.dp(a, 0.5f)));
            rl.topMargin = top + h * hour;
            rl.leftMargin = gutter;
            line.addView(rule, rl);
        }
        body.addView(line);
        if (timed.isEmpty() && allDay.isEmpty()) {
            TextView none = Ui.text(a, "Nothing on this day.", 15, Ui.DIM);
            none.setPadding(Ui.dp(a, 4), 0, 0, Ui.dp(a, 6));
            body.addView(none, 0);
        }

        // after layout, when the width is known: events side by side where they overlap, the now line, the scroll
        line.post(() -> {
            int width = line.getWidth() - gutter - Ui.dp(a, 4);
            if (width <= 0) return;
            for (List<Block> cluster : clusters(timed)) {
                int lanes = 0;
                for (Block b : cluster) lanes = Math.max(lanes, b.lane + 1);
                for (Block b : cluster) {
                    View v = block(b.e, b.end - b.start >= 45);
                    FrameLayout.LayoutParams lp = new FrameLayout.LayoutParams(width / lanes - Ui.dp(a, 3),
                            Math.max(Ui.dp(a, 24), (b.end - b.start) * hour / 60 - Ui.dp(a, 2)));
                    lp.leftMargin = gutter + b.lane * width / lanes;
                    lp.topMargin = top + b.start * hour / 60 + Ui.dp(a, 1);
                    line.addView(v, lp);
                }
            }
            int nowMin = -1;
            if (focus.equals(today)) {
                LocalTime t = LocalTime.now(TZ);
                nowMin = t.getHour() * 60 + t.getMinute();
                View now = new View(a);
                now.setBackgroundColor(Ui.RED);
                FrameLayout.LayoutParams nl = new FrameLayout.LayoutParams(-1, Ui.dp(a, 2));
                nl.leftMargin = gutter - Ui.dp(a, 4);
                nl.topMargin = top + nowMin * hour / 60;
                line.addView(now, nl);
                View dot = new View(a);
                dot.setBackground(Ui.round(a, Ui.RED, 5));
                FrameLayout.LayoutParams dl = new FrameLayout.LayoutParams(Ui.dp(a, 10), Ui.dp(a, 10));
                dl.leftMargin = gutter - Ui.dp(a, 8);
                dl.topMargin = top + nowMin * hour / 60 - Ui.dp(a, 4);
                line.addView(dot, dl);
            }
            int from = nowMin >= 0 ? Math.max(0, nowMin - 60) : timed.isEmpty() ? 7 * 60 : Math.max(0, minutes(timed.get(0).optString("time")) - 30);
            sv.smoothScrollTo(0, line.getTop() + ((View) line.getParent()).getTop() + from * hour / 60);
        });
    }

    private View block(JSONObject e, boolean tall) {
        int c = color(e);
        LinearLayout b = Ui.vbox(a);
        GradientDrawable g = Ui.round(a, (c & 0x00FFFFFF) | 0x38000000, 10);
        g.setStroke(Ui.dp(a, 1), (c & 0x00FFFFFF) | 0x99000000);
        b.setBackground(Ui.touch(a, g, 10));
        b.setPadding(Ui.dp(a, 8), Ui.dp(a, 3), Ui.dp(a, 6), Ui.dp(a, 3));
        TextView t = Ui.text(a, e.optString("title"), 13, Ui.TEXT);
        t.setTypeface(Ui.MEDIUM);
        t.setMaxLines(tall ? 2 : 1);
        t.setEllipsize(android.text.TextUtils.TruncateAt.END);
        b.addView(t);
        if (tall) b.addView(Ui.text(a, e.optString("time") + (e.has("end") ? "–" + e.optString("end") : ""), 11, Ui.DIM));
        if (karu(e) && !e.isNull("id")) b.setOnLongClickListener(v -> { remove(e); return true; });
        if (karu(e) && !e.isNull("id")) b.setOnClickListener(v -> eventForm(e));
        else b.setOnClickListener(v -> status.setText(e.optString("title") + ", " + e.optString("time")
                + (e.has("end") ? "–" + e.optString("end") : "") + (karu(e) ? " (Karu's calendar)" : " (your phone's)")));
        return b;
    }

    private static final class Block {
        final JSONObject e; final int start, end; int lane;
        Block(JSONObject e, int start, int end) { this.e = e; this.start = start; this.end = end; }
    }

    private static int minutes(String hhmm) {
        try { return Integer.parseInt(hhmm.substring(0, 2)) * 60 + Integer.parseInt(hhmm.substring(3, 5)); }
        catch (RuntimeException x) { return 0; }
    }

    /** Groups of events that overlap, each event in the first free lane of its group. No end: an hour. */
    private static List<List<Block>> clusters(List<JSONObject> timed) {
        List<Block> all = new ArrayList<>();
        for (JSONObject e : timed) {
            int s = minutes(e.optString("time"));
            int end = e.has("end") ? minutes(e.optString("end")) : s + 60;
            all.add(new Block(e, s, Math.min(24 * 60, Math.max(end, s + 30))));
        }
        all.sort((x, y) -> x.start - y.start);
        List<List<Block>> out = new ArrayList<>();
        List<Block> cur = null;
        List<Integer> laneEnds = new ArrayList<>();
        int curEnd = -1;
        for (Block b : all) {
            if (cur == null || b.start >= curEnd) { cur = new ArrayList<>(); out.add(cur); laneEnds.clear(); curEnd = -1; }
            int lane = 0;
            while (lane < laneEnds.size() && laneEnds.get(lane) > b.start) lane++;
            if (lane == laneEnds.size()) laneEnds.add(b.end); else laneEnds.set(lane, b.end);
            b.lane = lane;
            cur.add(b);
            curEnd = Math.max(curEnd, b.end);
        }
        return out;
    }

    static String dayName(LocalDate d, LocalDate today) {
        if (d.equals(today)) return "Today";
        if (d.equals(today.plusDays(1))) return "Tomorrow";
        if (d.equals(today.minusDays(1))) return "Yesterday";
        String f = d.getYear() == today.getYear() ? "EEEE d MMMM" : "EEEE d MMMM yyyy";
        return d.format(DateTimeFormatter.ofPattern(f, Locale.UK));
    }

    /** A column that also notices sideways flings (‹ ›) without taking taps or the scroll from what's inside. */
    private static final class Swipe extends LinearLayout {
        private final GestureDetector detector;

        Swipe(Context c, java.util.function.IntConsumer go) {
            super(c);
            detector = new GestureDetector(c, new GestureDetector.SimpleOnGestureListener() {
                @Override
                public boolean onFling(MotionEvent e1, MotionEvent e2, float vx, float vy) {
                    if (e1 == null || Math.abs(vx) < 900 || Math.abs(vx) < 2 * Math.abs(vy)
                            || Math.abs(e2.getX() - e1.getX()) < Ui.dp(c, 60)) return false;
                    go.accept(vx < 0 ? 1 : -1);
                    return true;
                }
            });
        }

        @Override
        public boolean dispatchTouchEvent(MotionEvent ev) {
            detector.onTouchEvent(ev);
            return super.dispatchTouchEvent(ev);
        }
    }
}
