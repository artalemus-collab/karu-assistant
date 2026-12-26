package net.karu.phone;

import android.content.Context;
import android.content.SharedPreferences;
import android.graphics.Canvas;
import android.graphics.LinearGradient;
import android.graphics.Paint;
import android.graphics.RadialGradient;
import android.graphics.Shader;
import android.os.SystemClock;
import android.view.View;

import org.json.JSONObject;

import java.time.LocalTime;
import java.time.ZoneId;
import java.util.Random;

/**
 * Every screen's background: a simpler, native version of the main screen's weather sky (scene.js on /phone/stage),
 * so the whole app feels like one place. The same sky colours for the real time of day and weather (glance.py's
 * "sky", remembered, so a screen opened offline still has the last one), the sun or moon glowing where it stands,
 * a few soft clouds drifting, rain or snow falling; dimmed a little so the glass cards and white text stay readable.
 * About 15 frames a second while it's on screen with something moving, nothing when it isn't.
 */
final class SkyView extends View {
    // scene.js's PAL: top, middle, horizon for [clear, overcast]; and its cloud colours
    private static final String[] TODS = {"night", "dawn", "day", "golden", "dusk"};
    private static final int[][][] PAL = {
            {{0xFF02040C, 0xFF0A1330, 0xFF1D2A57}, {0xFF07090F, 0xFF12161F, 0xFF222833}},
            {{0xFF1B2950, 0xFFB25F88, 0xFFF4AE8A}, {0xFF272C3A, 0xFF615B6D, 0xFF9A888C}},
            {{0xFF1660C2, 0xFF4A9DE6, 0xFFB4DDF7}, {0xFF56657A, 0xFF8292A3, 0xFFB4BFCA}},
            {{0xFF24427F, 0xFFDC7F4D, 0xFFFFD49A}, {0xFF45485A, 0xFF8A7A76, 0xFFBEA28E}},
            {{0xFF0D0B26, 0xFF4F2767, 0xFFCF5F78}, {0xFF191823, 0xFF38303F, 0xFF665060}}};
    private static final int[] CLOUD = {0xFF4D5770, 0xFFFFD2CC, 0xFFFFFFFF, 0xFFFFDCB6, 0xFFE19AAE};
    private static final java.util.Set<SkyView> LIVE = java.util.Collections.newSetFromMap(new java.util.WeakHashMap<>());

    private final Paint base = new Paint(), glow = new Paint(Paint.ANTI_ALIAS_FLAG), cloud = new Paint(Paint.ANTI_ALIAS_FLAG),
            drop = new Paint(Paint.ANTI_ALIAS_FLAG), dim = new Paint();
    private String sig = "";
    private int tod;
    private String cond = "clear";
    private float intensity = .6f, cover = .2f, sun = .5f, night = .5f;
    private float[][] clouds, parts;   // x, y, size, speed (fractions of the view)

    SkyView(Context c) {
        super(c);
        LIVE.add(this);
        read();
    }

    /** /phone/glance's "sky": remembered for every screen and every SkyView redrawn. */
    static void set(Context c, JSONObject sky) {
        if (sky == null) return;
        Karu.prefs(c).edit().putString("sky", sky.toString()).putLong("sky_at", System.currentTimeMillis()).apply();
        for (SkyView v : LIVE) { v.read(); v.invalidate(); }
    }

    private void read() {
        SharedPreferences p = Karu.prefs(getContext());
        JSONObject j = null;
        try { j = new JSONObject(p.getString("sky", "{}")); } catch (Exception ignored) {}
        boolean old = System.currentTimeMillis() - p.getLong("sky_at", 0) > 3 * 3600_000L;
        String t = j != null && !old ? j.optString("tod") : "";
        if (t.isEmpty()) {   // nothing heard yet, or hours ago: by the clock
            int h = LocalTime.now(ZoneId.systemDefault()).getHour();
            t = h >= 8 && h < 16 ? "day" : h >= 16 && h < 17 ? "golden" : h >= 17 && h < 19 ? "dusk" : h >= 6 && h < 8 ? "dawn" : "night";
        }
        tod = 0;
        for (int i = 0; i < TODS.length; i++) if (TODS[i].equals(t)) tod = i;
        if (j != null) {
            cond = j.optString("cond", "clear");
            intensity = (float) j.optDouble("intensity", .6);
            cover = (float) j.optDouble("cover", .2);
            sun = (float) j.optDouble("sun", .5);
            night = (float) j.optDouble("night", .5);
        }
        sig = "";
    }

    private boolean over() { return cond.equals("cloudy") || cond.equals("fog") || cond.equals("rain") || cond.equals("storm") || cond.equals("snow"); }

    private static int mix(int a, int b, float t) {
        int r = (int) (((a >> 16) & 255) + (((b >> 16) & 255) - ((a >> 16) & 255)) * t),
                g = (int) (((a >> 8) & 255) + (((b >> 8) & 255) - ((a >> 8) & 255)) * t),
                bl = (int) ((a & 255) + ((b & 255) - (a & 255)) * t);
        return 0xFF000000 | r << 16 | g << 8 | bl;
    }

    private void build(int w, int h) {
        float dark = cond.equals("storm") ? .45f : cond.equals("rain") ? .25f * intensity : 0;
        int[] pal = PAL[tod][over() ? 1 : 0].clone();
        for (int i = 0; i < 3; i++) if (dark > 0) pal[i] = mix(pal[i], 0xFF05070B, dark);
        base.setShader(new LinearGradient(0, 0, 0, h, pal, new float[]{0f, .55f, 1f}, Shader.TileMode.CLAMP));
        Random r = new Random(w * 7L + h * 13L);
        int nc = cond.equals("clear") ? 0 : cond.equals("partly") ? 3 : 6;
        clouds = new float[nc][];
        for (int i = 0; i < nc; i++) clouds[i] = new float[]{r.nextFloat(), .05f + r.nextFloat() * .45f, .35f + r.nextFloat() * .35f, .004f + r.nextFloat() * .006f};
        boolean wet = cond.equals("rain") || cond.equals("storm"), snow = cond.equals("snow");
        int np = wet ? (int) (40 + 60 * intensity) : snow ? (int) (30 + 50 * intensity) : 0;
        parts = new float[np][];
        for (int i = 0; i < np; i++) parts[i] = new float[]{r.nextFloat(), r.nextFloat(), .5f + r.nextFloat() * .5f, wet ? .9f + r.nextFloat() * .5f : .05f + r.nextFloat() * .06f};
        drop.setColor(snow ? 0xCCFFFFFF : 0x66C8D8F0);
        drop.setStrokeWidth(Ui.dp(getContext(), snow ? 3 : 1.2f));
        drop.setStrokeCap(Paint.Cap.ROUND);
        dim.setColor(0x400B1026);   // a veil, so the glass and the white text read on a bright day
        sig = w + "x" + h;
    }

    @Override
    protected void onDraw(Canvas c) {
        int w = getWidth(), h = getHeight();
        if (w == 0 || h == 0) return;
        if (!sig.equals(w + "x" + h)) build(w, h);
        c.drawRect(0, 0, w, h, base);
        float t = SystemClock.uptimeMillis() / 1000f, big = Math.max(w, h);
        boolean isNight = tod == 0, moving = parts.length > 0 || clouds.length > 0;
        // the sun (day) or the moon (night) along an arc across the top, unless it's overcast
        if (!over()) {
            float f = isNight ? night : sun, x = w * (.1f + .8f * f), y = h * (.32f - .22f * (float) Math.sin(Math.PI * f));
            int col = isNight ? 0xFFE8ECFF : tod == 2 ? 0xFFFFF4D0 : 0xFFFFC98A;
            float rad = big * (isNight ? .18f : .3f);
            glow.setShader(new RadialGradient(x, y, rad, new int[]{(col & 0xFFFFFF) | 0xD0000000, (col & 0xFFFFFF) | 0x30000000, col & 0xFFFFFF},
                    new float[]{0f, .12f, 1f}, Shader.TileMode.CLAMP));
            c.drawCircle(x, y, rad, glow);
        }
        // soft clouds drifting sideways
        int cc = CLOUD[tod];
        int a = (int) ((over() ? 70 : 50) * Math.max(.4f, cover));
        for (float[] k : clouds) {
            float x = ((k[0] + t * k[3]) % 1.4f - .2f) * w, y = k[1] * h, rad = k[2] * w;
            cloud.setShader(new RadialGradient(x, y, rad, new int[]{(cc & 0xFFFFFF) | (a << 24), cc & 0xFFFFFF}, null, Shader.TileMode.CLAMP));
            c.save();
            c.scale(1f, .45f, x, y);
            c.drawCircle(x, y, rad, cloud);
            c.restore();
        }
        // rain streaks or snowflakes
        boolean snow = cond.equals("snow");
        for (float[] p : parts) {
            float y = ((p[1] + t * p[3]) % 1f) * h, x = (p[0] + (snow ? .02f * (float) Math.sin(t + p[0] * 20) : -.08f * y / h)) * w;
            if (snow) c.drawPoint(x, y, drop);
            else c.drawLine(x, y, x - w * .012f, y + h * .03f * p[2], drop);
        }
        c.drawRect(0, 0, w, h, dim);
        if (moving && isShown()) postInvalidateDelayed(parts.length > 0 ? 66 : 200);
    }
}
