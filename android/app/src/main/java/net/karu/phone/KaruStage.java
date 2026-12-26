package net.karu.phone;

import android.annotation.SuppressLint;
import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.RadialGradient;
import android.graphics.Shader;
import android.os.SystemClock;
import android.view.Gravity;
import android.view.View;
import android.webkit.JavascriptInterface;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.TextView;

/**
 * Karu himself on the main screen: the dashboard's own bear (karu.js, from /phone/karu) in a transparent web
 * view, so he looks and moves exactly as on the big screen. A glow under his feet shows what he's doing:
 * red-pink listening, violet thinking, gold talking. A tap on him calls onTap (start talking).
 */
@SuppressLint("ViewConstructor")
final class KaruStage extends FrameLayout {
    private final WebView web;
    private final Glow glow;
    private final TextView fallback;
    private final Runnable onTap;
    private boolean loaded;
    private String state = "wait";
    private boolean music;

    @SuppressLint({"SetJavaScriptEnabled", "AddJavascriptInterface"})
    KaruStage(Context c, Runnable onTap) {
        super(c);
        this.onTap = onTap;
        glow = new Glow(c);
        addView(glow, new LayoutParams(-1, -1));
        web = new WebView(c);
        web.setBackgroundColor(Color.TRANSPARENT);
        web.setVerticalScrollBarEnabled(false);
        web.setHorizontalScrollBarEnabled(false);
        web.setOverScrollMode(OVER_SCROLL_NEVER);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setMediaPlaybackRequiresUserGesture(true);
        web.addJavascriptInterface(new Bridge(), "KaruApp");   // only tap(): his page is Karu's own, over Tailscale
        web.setWebViewClient(new WebViewClient() {
            @Override public void onPageFinished(WebView v, String url) { loaded = true; push(); }
            @Override public void onReceivedError(WebView v, WebResourceRequest r, WebResourceError e) {
                if (r.isForMainFrame()) { web.setVisibility(GONE); fallback.setVisibility(VISIBLE); }
            }
            @Override public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) { return true; }
        });
        LayoutParams wl = new LayoutParams(-1, -1);
        wl.bottomMargin = Ui.dp(c, 6);
        addView(web, wl);
        fallback = Ui.text(c, "🐻", 96, Ui.TEXT);   // no server: still a duck, still tappable
        fallback.setGravity(Gravity.CENTER);
        fallback.setVisibility(GONE);
        fallback.setOnClickListener(v -> onTap.run());
        addView(fallback, new LayoutParams(-1, -1));
        web.loadUrl(Karu.url(c) + "/phone/karu");
    }

    /** wait | listen | think | speak | dance | sleep */
    void setState(String s, boolean musicPlaying) {
        if (s.equals(state) && musicPlaying == music) return;
        state = s;
        music = musicPlaying;
        glow.set(s);
        push();
    }

    void voice(float level) {
        if (loaded) web.evaluateJavascript("karuVoice(" + Math.round(level * 100) / 100f + ")", null);
        glow.level = level;
    }

    void cue(String gesture) {
        if (loaded) web.evaluateJavascript("karuCue('" + gesture.replaceAll("[^a-zA-Z]", "") + "')", null);
    }

    void reload() {
        loaded = false;
        fallback.setVisibility(GONE);
        web.setVisibility(VISIBLE);
        web.loadUrl(Karu.url(getContext()) + "/phone/karu");
    }

    void destroy() { web.destroy(); }

    private void push() {
        if (!loaded) return;
        web.evaluateJavascript("karuState('" + state + "',false," + music + ")", null);   // (karu.js has a thinking pose of its own)
    }

    private final class Bridge {
        @JavascriptInterface
        public void tap() { post(onTap); }
    }

    /** The soft light on the floor under him. */
    private static final class Glow extends View {
        private final Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
        private int color = 0xFFFFD54A;
        private String s = "wait";
        float level;

        Glow(Context c) { super(c); }

        void set(String state) {
            s = state;
            color = state.equals("listen") ? 0xFFFF5A7A : state.equals("think") ? 0xFF8E6CFF
                    : state.equals("speak") ? 0xFFFFC94A : state.equals("dance") ? 0xFF4FE3C1 : 0xFFFFD54A;
            invalidate();
        }

        @Override
        protected void onDraw(Canvas c) {
            float w = getWidth(), h = getHeight();
            if (w == 0) return;
            float t = SystemClock.uptimeMillis() / 1000f;
            boolean busy = !s.equals("wait") && !s.equals("sleep");
            float pulse = busy ? 0.75f + 0.25f * (float) Math.sin(t * (s.equals("think") ? 5 : 3)) : 0.55f;
            if (s.equals("speak")) pulse = 0.6f + 0.4f * Math.min(1, level * 1.5f);
            int a = (int) (pulse * (busy ? 150 : 90));
            float rx = w * 0.42f, cy = h * 0.93f;
            p.setShader(new RadialGradient(0, 0, rx, new int[]{(color & 0xFFFFFF) | (a << 24), color & 0xFFFFFF},
                    null, Shader.TileMode.CLAMP));
            c.save();
            c.translate(w / 2, cy);
            c.scale(1f, 0.28f);
            c.drawCircle(0, 0, rx, p);
            c.restore();
            if (busy && isShown()) postInvalidateDelayed(40);
        }
    }
}
