package net.karu.phone;

import android.content.Context;
import android.content.res.ColorStateList;
import android.graphics.Typeface;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;

/**
 * The app's look, shared by every screen: frosted glass on the sky (SkyView: the main screen's weather sky, simpler),
 * Karu's gold for what matters.
 * Glass is a light, see-through fill with a thin bright edge; the aurora behind gives it its colour.
 */
final class Ui {
    static final int BG = 0xFF0B1026,          // behind everything (and dark text on gold)
            CARD = 0x1FFFFFFF, CARD2 = 0x33FFFFFF,  // glass, and a brighter glass for things on glass
            EDGE = 0x38FFFFFF,
            ACCENT = 0xFFFFD54A, ACCENT2 = 0xFFFFA53A,
            TEXT = 0xFFF3F5FF, DIM = 0xFFA9B1D6,
            RED = 0xFFFF6B81, GREEN = 0xFF5FE0A0, ORANGE = 0xFFFFB547, BLUE = 0xFF7AB8FF;
    static final Typeface BOLD = Typeface.create(Typeface.SANS_SERIF, 700, false),
            MEDIUM = Typeface.create(Typeface.SANS_SERIF, 500, false);

    private Ui() {}

    static int dp(Context c, float v) { return Math.round(v * c.getResources().getDisplayMetrics().density); }

    /** A flat rounded shape (for small things: chips, the cover behind an image). */
    static GradientDrawable round(Context c, int color, int radiusDp) {
        GradientDrawable d = new GradientDrawable();
        d.setColor(color);
        d.setCornerRadius(dp(c, radiusDp));
        return d;
    }

    /** Frosted glass: a little brighter at the top, a hairline of light around. */
    static GradientDrawable glass(Context c, int radiusDp) {
        GradientDrawable d = new GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM, new int[]{0x2BFFFFFF, 0x12FFFFFF});
        d.setCornerRadius(dp(c, radiusDp));
        d.setStroke(Math.max(1, dp(c, 1) / 2 + 1), EDGE);
        return d;
    }

    static GradientDrawable gold(Context c, int radiusDp) {
        GradientDrawable d = new GradientDrawable(GradientDrawable.Orientation.TL_BR, new int[]{ACCENT, ACCENT2});
        d.setCornerRadius(dp(c, radiusDp));
        return d;
    }

    /** content (may be null), with a soft light ripple when touched, kept inside the same rounded shape. */
    static Drawable touch(Context c, Drawable content, int radiusDp) {
        return new RippleDrawable(ColorStateList.valueOf(0x30FFFFFF), content, round(c, 0xFFFFFFFF, radiusDp));
    }

    static TextView text(Context c, String s, float sp, int color) {
        TextView t = new TextView(c);
        t.setText(s);
        t.setTextSize(sp);
        t.setTextColor(color);
        return t;
    }

    static TextView title(Context c, String s) {
        TextView t = text(c, s, 28, TEXT);
        t.setTypeface(BOLD);
        t.setLetterSpacing(-0.01f);
        return t;
    }

    static TextView heading(Context c, String s) {
        TextView t = text(c, s, 12, DIM);
        t.setAllCaps(true);
        t.setLetterSpacing(0.1f);
        t.setTypeface(MEDIUM);
        t.setPadding(dp(c, 6), dp(c, 18), 0, dp(c, 6));
        return t;
    }

    static Button button(Context c, String label, boolean primary) {
        Button b = new Button(c);
        b.setText(label);
        b.setAllCaps(false);
        b.setTypeface(MEDIUM);
        b.setTextColor(primary ? BG : TEXT);
        b.setBackground(touch(c, primary ? gold(c, 22) : glass(c, 22), 22));
        b.setStateListAnimator(null);
        b.setElevation(0);
        b.setPadding(dp(c, 18), 0, dp(c, 18), 0);
        b.setMinWidth(0);
        b.setMinimumWidth(0);
        b.setMinHeight(0);
        b.setMinimumHeight(0);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-2, dp(c, 44));
        lp.setMargins(dp(c, 4), dp(c, 4), dp(c, 4), dp(c, 4));
        b.setLayoutParams(lp);
        return b;
    }

    static EditText field(Context c, String hint) {
        EditText e = new EditText(c);
        e.setHint(hint);
        e.setHintTextColor(DIM);
        e.setTextColor(TEXT);
        e.setSingleLine(true);
        e.setBackground(glass(c, 22));
        e.setPadding(dp(c, 18), dp(c, 11), dp(c, 18), dp(c, 11));
        return e;
    }

    static LinearLayout vbox(Context c) {
        LinearLayout l = new LinearLayout(c);
        l.setOrientation(LinearLayout.VERTICAL);
        return l;
    }

    static LinearLayout hbox(Context c) {
        LinearLayout l = new LinearLayout(c);
        l.setGravity(Gravity.CENTER_VERTICAL);
        return l;
    }

    /** A glass panel, full width, with a little space below. */
    static LinearLayout card(Context c) {
        LinearLayout l = vbox(c);
        l.setBackground(glass(c, 24));
        l.setPadding(dp(c, 16), dp(c, 10), dp(c, 16), dp(c, 10));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
        lp.setMargins(0, dp(c, 4), 0, dp(c, 8));
        l.setLayoutParams(lp);
        return l;
    }

    /** A line in a card: a coloured dot (0 for none), a name and, on the right, a value. Ripples when tapped. */
    static LinearLayout row(Context c, int dot, String name, String value) {
        LinearLayout r = hbox(c);
        r.setPadding(dp(c, 2), dp(c, 9), dp(c, 2), dp(c, 9));
        r.setBackground(touch(c, null, 12));
        if (dot != 0) {
            View d = new View(c);
            d.setBackground(round(c, dot, 5));
            LinearLayout.LayoutParams dl = new LinearLayout.LayoutParams(dp(c, 9), dp(c, 9));
            dl.setMargins(0, 0, dp(c, 12), 0);
            r.addView(d, dl);
        }
        TextView n = text(c, name, 15, TEXT);
        r.addView(n, new LinearLayout.LayoutParams(0, -2, 1));
        if (value != null && !value.isEmpty()) {
            TextView v = text(c, value, 14, DIM);
            v.setGravity(Gravity.END);
            v.setPadding(dp(c, 10), 0, 0, 0);
            r.addView(v, new LinearLayout.LayoutParams(-2, -2));
        }
        return r;
    }

    /** A screen's top line: a big title and a small round glass action on the right (↻). */
    static LinearLayout header(Context c, String title, String action, View.OnClickListener click) {
        LinearLayout h = hbox(c);
        h.setPadding(dp(c, 4), dp(c, 6), 0, dp(c, 10));
        h.addView(title(c, title), new LinearLayout.LayoutParams(0, -2, 1));
        if (action != null) h.addView(iconButton(c, action, click));
        return h;
    }

    /** A round glass button with a symbol in it. */
    static TextView iconButton(Context c, String symbol, View.OnClickListener click) {
        TextView a = text(c, symbol, 18, TEXT);
        a.setGravity(Gravity.CENTER);
        a.setBackground(touch(c, glass(c, 22), 22));
        a.setOnClickListener(click);
        a.setLayoutParams(new LinearLayout.LayoutParams(dp(c, 44), dp(c, 44)));
        return a;
    }
}
