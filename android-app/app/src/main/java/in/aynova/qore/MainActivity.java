package in.aynova.qore;

import android.app.Activity;
import android.os.Bundle;
import android.graphics.Color;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.view.Gravity;
import android.view.View;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

public class MainActivity extends Activity {
    private WebView webView;
    private ProgressBar progress;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().setStatusBarColor(Color.rgb(28, 91, 57));
        getWindow().setNavigationBarColor(Color.rgb(248, 250, 247));
        showLoading();
        startEmbeddedServer();
    }

    private void showLoading() {
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setGravity(Gravity.CENTER);
        root.setBackgroundColor(Color.rgb(248, 250, 247));
        progress = new ProgressBar(this);
        root.addView(progress);
        TextView label = new TextView(this);
        label.setText("AYNOVA ERP V29\nStarting offline pharmacy system...");
        label.setTextSize(18);
        label.setTextColor(Color.rgb(35, 112, 70));
        label.setGravity(Gravity.CENTER);
        label.setPadding(24, 20, 24, 20);
        root.addView(label);
        setContentView(root);
    }

    private void startEmbeddedServer() {
        new Thread(() -> {
            try {
                if (!Python.isStarted()) Python.start(new AndroidPlatform(this));
                Python.getInstance().getModule("aynova_server")
                    .callAttr("start_server", getFilesDir().getAbsolutePath());
                Thread.sleep(1800);
                runOnUiThread(this::showErp);
            } catch (Exception e) {
                runOnUiThread(() -> showError(e.toString()));
            }
        }).start();
    }

    private void showErp() {
        webView = new WebView(this);
        WebSettings s = webView.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setSupportZoom(false);
        webView.setWebViewClient(new WebViewClient());
        setContentView(webView);
        webView.loadUrl("http://127.0.0.1:5000/");
    }

    private void showError(String message) {
        TextView error = new TextView(this);
        error.setText("AYNOVA ERP could not start.\n" + message);
        error.setTextSize(15);
        error.setPadding(24, 40, 24, 40);
        setContentView(error);
    }

    @Override public void onBackPressed() {
        if (webView != null && webView.canGoBack()) webView.goBack();
        else super.onBackPressed();
    }
}
