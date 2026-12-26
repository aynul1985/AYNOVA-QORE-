package in.aynova.qore;

import android.app.Activity;
import android.os.Bundle;
import android.graphics.Color;
import android.view.Gravity;
import android.view.View;
import android.webkit.CookieManager;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.content.Intent;
import android.content.pm.PackageManager;

public class MainActivity extends Activity {
    private static final String ERP_URL = "http://127.0.0.1:5000/";
    private WebView webView;
    private LinearLayout fallback;
    private ProgressBar progress;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().setStatusBarColor(Color.rgb(28, 91, 57));
        getWindow().setNavigationBarColor(Color.rgb(248, 250, 247));
        showShell();
        openErp();
    }

    private TextView text(String value, int size, int color) {
        TextView t = new TextView(this);
        t.setText(value);
        t.setTextSize(size);
        t.setTextColor(color);
        t.setGravity(Gravity.CENTER);
        t.setPadding(18, 12, 18, 12);
        return t;
    }

    private void showShell() {
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(Color.rgb(248, 250, 247));
        progress = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        progress.setIndeterminate(true);
        root.addView(progress, new LinearLayout.LayoutParams(-1, 5));

        webView = new WebView(this);
        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setDatabaseEnabled(true);
        settings.setLoadsImagesAutomatically(true);
        settings.setSupportZoom(false);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        CookieManager.getInstance().setAcceptCookie(true);
        CookieManager.getInstance().setAcceptThirdPartyCookies(webView, false);
        webView.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                String host = request.getUrl().getHost();
                if (host != null && (host.equals("127.0.0.1") || host.equals("localhost"))) return false;
                return true;
            }
            @Override public void onPageFinished(WebView view, String url) {
                progress.setVisibility(View.GONE);
                fallback.setVisibility(View.GONE);
                webView.setVisibility(View.VISIBLE);
            }
            @Override public void onReceivedError(WebView view, WebResourceRequest request, android.webkit.WebResourceError error) {
                if (request.isForMainFrame()) showServerHelp();
            }
        });
        root.addView(webView, new LinearLayout.LayoutParams(-1, 0, 1));

        fallback = new LinearLayout(this);
        fallback.setOrientation(LinearLayout.VERTICAL);
        fallback.setGravity(Gravity.CENTER);
        fallback.setPadding(24, 30, 24, 30);
        fallback.setBackgroundColor(Color.rgb(248, 250, 247));
        fallback.addView(text("AYNOVA ERP", 28, Color.rgb(35, 112, 70)));
        fallback.addView(text("V29 Pharmacy Management", 16, Color.rgb(45, 65, 50)));
        fallback.addView(text("ERP server is not running yet. Start the AYNOVA V29 server in Termux, then return here and tap Retry.", 16, Color.DKGRAY));
        Button termux = new Button(this);
        termux.setText("OPEN TERMUX");
        termux.setOnClickListener(v -> openTermux());
        fallback.addView(termux);
        Button retry = new Button(this);
        retry.setText("RETRY / OPEN ERP");
        retry.setOnClickListener(v -> openErp());
        fallback.addView(retry);
        root.addView(fallback, new LinearLayout.LayoutParams(-1, -1));
        setContentView(root);
    }

    private void showServerHelp() {
        runOnUiThread(() -> {
            progress.setVisibility(View.GONE);
            webView.setVisibility(View.GONE);
            fallback.setVisibility(View.VISIBLE);
        });
    }

    private void openErp() {
        fallback.setVisibility(View.GONE);
        webView.setVisibility(View.VISIBLE);
        progress.setVisibility(View.VISIBLE);
        webView.loadUrl(ERP_URL);
    }

    private void openTermux() {
        Intent launch = getPackageManager().getLaunchIntentForPackage("com.termux");
        if (launch != null) startActivity(launch);
        else showServerHelp();
    }

    @Override public void onBackPressed() {
        if (webView != null && webView.canGoBack()) webView.goBack();
        else super.onBackPressed();
    }
}
