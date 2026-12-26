package net.karu.phone;

import android.Manifest;
import android.annotation.SuppressLint;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.net.Uri;
import android.view.View;
import android.webkit.PermissionRequest;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.TextView;

/**
 * Karu by buttons, and "What Karu can do" with a switch on each thing: the server's own page (taskd/guide.html), the
 * same one the dashboard's menu opens, so both always show the same list. The token goes in the address's #fragment,
 * which stays on the phone (the page takes it out at once); the page is Karu's own, over Tailscale, and can't leave it.
 */
final class GuidePage extends Page {
    private WebView web;
    private TextView problem;
    private boolean loaded;

    GuidePage(TalkActivity a) { super(a); }

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    View build() {
        FrameLayout root = new FrameLayout(a);
        web = new WebView(a);
        web.setBackgroundColor(Color.TRANSPARENT);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setDomStorageEnabled(true);   // the page keeps the token for itself in sessionStorage
        web.setWebViewClient(new WebViewClient() {
            @Override public void onPageFinished(WebView v, String url) { loaded = true; }
            @Override public void onReceivedError(WebView v, WebResourceRequest r, WebResourceError e) {
                if (r.isForMainFrame()) { loaded = false; web.setVisibility(View.GONE); problem.setVisibility(View.VISIBLE); }
            }
            @Override public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                return !String.valueOf(r.getUrl()).startsWith(Karu.url(a));   // nowhere but Karu
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override public void onPermissionRequest(PermissionRequest r) {   // the page's microphone button
                boolean mic = a.checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED;
                Uri o = r.getOrigin();
                if (mic && o != null && Karu.url(a).startsWith(o.toString().replaceAll("/$", ""))) r.grant(new String[]{PermissionRequest.RESOURCE_AUDIO_CAPTURE});
                else r.deny();
            }
        });
        root.addView(web, new FrameLayout.LayoutParams(-1, -1));
        problem = Ui.text(a, "Can't reach Karu right now.\nTap to try again.", 16, Ui.DIM);
        problem.setGravity(android.view.Gravity.CENTER);
        problem.setVisibility(View.GONE);
        problem.setOnClickListener(v -> load());
        root.addView(problem, new FrameLayout.LayoutParams(-1, -1));
        return root;
    }

    private void load() {
        problem.setVisibility(View.GONE);
        web.setVisibility(View.VISIBLE);
        web.loadUrl(Karu.url(a) + "/guide?app=1#t=" + Uri.encode(Karu.prefs(a).getString("token", "")));
    }

    @Override
    void shown() { if (!loaded) load(); }

    @Override
    void open(org.json.JSONObject args) { loaded = false; }   // asked for by voice: from the start again
}
