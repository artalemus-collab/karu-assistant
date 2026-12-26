package net.karu.phone;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.LinearGradient;
import android.graphics.Matrix;
import android.graphics.Paint;
import android.graphics.RadialGradient;
import android.graphics.Shader;
import android.os.SystemClock;
import android.view.View;

import java.time.LocalTime;
import java.time.ZoneId;

/**
 * The app's background: a dark sky with a few big soft lights drifting slowly, tinted by the time of day in
 * home time (warm mornings, blue days, orange-pink evenings, violet nights), like the dashboard's aurora. The glass
 * cards sit on top of it. About 20 frames a second while it's on screen, nothing when it isn't.
 */
final class AuroraView extends View {
    private static final float[][] SPOTS = {   // x, y, radius (of the longer side), drift speed, phase
            {0.15f, 0.12f, 0.75f, 0.050f, 0f}, {0.90f, 0.30f, 0.65f, 0.037f, 2f},
            {0.25f, 0.78f, 0.80f, 0.043f, 4f}, {0.85f, 0.92f, 0.60f, 0.031f, 1f}};
    private final Paint base = new Paint(), spot = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Matrix m = new Matrix();
    private RadialGradient[] shaders;
    private int[] palette;
    private int hourSeen = -1;

    AuroraView(Context c) { super(c); }

    /** Base top, base bottom, then four light colours. */
    private static int[] palette(int h) {
        if (h >= 6 && h < 11) return new int[]{0xFF101A3C, 0xFF2A1C4A, 0xFFFF8A65, 0xFFFFC94A, 0xFF4FC3F7, 0xFF8E6CFF};
        if (h >= 11 && h < 17) return new int[]{0xFF0C1F4A, 0xFF162A5E, 0xFF3FA2F5, 0xFF26C6DA, 0xFF6CE3B8, 0xFFFFC94A};
        if (h >= 17 && h < 22) return new int[]{0xFF150E33, 0xFF2A0E38, 0xFFFF7043, 0xFFFF4F9A, 0xFF7C4DFF, 0xFFFFB547};
        return new int[]{0xFF070B1F, 0xFF120F30, 0xFF6A4CFF, 0xFF1FB5C9, 0xFFB44CFF, 0xFF3D5AFE};
    }

    @Override
    protected void onSizeChanged(int w, int h, int ow, int oh) { shaders = null; }

    @Override
    protected void onDraw(Canvas c) {
        int w = getWidth(), h = getHeight();
        if (w == 0 || h == 0) return;
        int hour = LocalTime.now(ZoneId.systemDefault()).getHour();
        if (shaders == null || hour != hourSeen) {
            hourSeen = hour;
            palette = palette(hour);
            base.setShader(new LinearGradient(0, 0, 0, h, palette[0], palette[1], Shader.TileMode.CLAMP));
            float big = Math.max(w, h);
            shaders = new RadialGradient[SPOTS.length];
            for (int i = 0; i < SPOTS.length; i++) {
                int col = palette[2 + i];
                shaders[i] = new RadialGradient(0, 0, SPOTS[i][2] * big,
                        new int[]{(col & 0x00FFFFFF) | 0x73000000, (col & 0x00FFFFFF) | 0x26000000, col & 0x00FFFFFF},
                        new float[]{0f, 0.45f, 1f}, Shader.TileMode.CLAMP);
            }
        }
        c.drawRect(0, 0, w, h, base);
        float t = SystemClock.uptimeMillis() / 1000f;
        for (int i = 0; i < SPOTS.length; i++) {
            float[] s = SPOTS[i];
            float x = w * (s[0] + 0.10f * (float) Math.sin(t * s[3] * 6.283f + s[4]));
            float y = h * (s[1] + 0.06f * (float) Math.cos(t * s[3] * 5.1f + s[4]));
            m.setTranslate(x, y);
            shaders[i].setLocalMatrix(m);
            spot.setShader(shaders[i]);
            c.drawRect(0, 0, w, h, spot);
        }
        if (isShown()) postInvalidateDelayed(50);
    }
}
