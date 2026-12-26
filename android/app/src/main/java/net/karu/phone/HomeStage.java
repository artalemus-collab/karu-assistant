package net.karu.phone;

import android.annotation.SuppressLint;
import android.content.Context;
import android.graphics.Color;
import android.view.Gravity;
import android.webkit.JavascriptInterface;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.TextView;

import org.json.JSONObject;

/**
 * The main screen's whole background, as on the dashboard: the real weather and time of day (scene.js), Karu on
 * his mound and the family's street in front of him (village.js: walking when out, sitting on the bench at home),
 * all from /phone/stage in one web view behind the app's own text and buttons. place() says where the gap between
 * the top and bottom parts is, so Karu stands there; people() passes the family in (the page holds nothing private).
 * Without the server: the aurora behind and a plain bear in the gap, still tappable.
 */
@SuppressLint("ViewConstructor")
final class HomeStage extends FrameLayout {
    private final WebView web;
    private final TextView fallback;
    private final Runnable onTap;
    private boolean loaded;
    private String state = "wait", people;
    private boolean music;
    private int top = -1, height;

    @SuppressLint({"SetJavaScriptEnabled", "AddJavascriptInterface"})
    HomeStage(Context c, Runnable onTap) {
        super(c);
        this.onTap = onTap;
        web = new WebView(c);
        web.setBackgroundColor(Color.TRANSPARENT);
        web.setVerticalScrollBarEnabled(false);
        web.setHorizontalScrollBarEnabled(false);
        web.setOverScrollMode(OVER_SCROLL_NEVER);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setMediaPlaybackRequiresUserGesture(true);
        web.addJavascriptInterface(new Bridge(), "KaruApp");   // only tap(): the page is Karu's own, over Tailscale
        web.setWebViewClient(new WebViewClient() {
            @Override public void onPageFinished(WebView v, String url) { loaded = true; push(); }
            @Override public void onReceivedError(WebView v, WebResourceRequest r, WebResourceError e) {
                if (r.isForMainFrame()) { web.setVisibility(GONE); fallback.setVisibility(VISIBLE); }
            }
            @Override public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) { return true; }
        });
        addView(web, new LayoutParams(-1, -1));
        fallback = Ui.text(c, "🐻", 96, Ui.TEXT);
        fallback.setGravity(Gravity.CENTER);
        fallback.setVisibility(GONE);
        fallback.setOnClickListener(v -> onTap.run());
        addView(fallback, new LayoutParams(-1, Ui.dp(c, 200)));
        web.loadUrl(Karu.url(c) + "/phone/stage");
    }

    /** wait | listen | think | speak | dance | sleep */
    void setState(String s, boolean musicPlaying) {
        if (s.equals(state) && musicPlaying == music) return;
        state = s;
        music = musicPlaying;
        push();
    }

    void voice(float level) {
        if (loaded) web.evaluateJavascript("karuVoice(" + Math.round(level * 100) / 100f + ")", null);
    }

    /** Karu's stage: from y top (px, in this view), h px high. */
    void place(int topPx, int h) {
        if (topPx == top && h == height) return;
        top = topPx;
        height = h;
        LayoutParams lp = (LayoutParams) fallback.getLayoutParams();
        lp.topMargin = topPx;
        lp.height = Math.max(Ui.dp(getContext(), 120), h);
        fallback.setLayoutParams(lp);
        push();
    }

    /** {"people": [{"name", "home", "state", "km"}]} (glance.py's "village"). */
    void people(JSONObject j) {
        if (j == null) return;
        people = j.toString();
        push();
    }

    void reload() {
        loaded = false;
        fallback.setVisibility(GONE);
        web.setVisibility(VISIBLE);
        web.loadUrl(Karu.url(getContext()) + "/phone/stage");
    }

    /** Off screen (another tab, the app in the background): the sky stops drawing. */
    void pause() { web.onPause(); }

    void resume() { web.onResume(); }

    void destroy() { web.destroy(); }

    private void push() {
        if (!loaded) return;
        float d = getResources().getDisplayMetrics().density;
        if (top >= 0) web.evaluateJavascript("stagePlace(" + Math.round(top / d) + "," + Math.round(height / d) + ")", null);
        web.evaluateJavascript("karuState('" + state + "',false," + music + ")", null);
        if (people != null) web.evaluateJavascript("stagePeople(" + people + ")", null);
    }

    private final class Bridge {
        @JavascriptInterface
        public void tap() { post(onTap); }
    }
}
