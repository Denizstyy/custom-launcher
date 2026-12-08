package io.github.denizstyy.customlauncher.remote

import android.annotation.SuppressLint
import android.content.ClipboardManager
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.view.View
import android.webkit.JavascriptInterface
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.EditText
import android.widget.TextView
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.appcompat.app.AppCompatActivity
import com.journeyapps.barcodescanner.ScanContract
import com.journeyapps.barcodescanner.ScanOptions

/**
 * Custom Launcher kumandası.
 *
 * Bilgisayardaki Custom Launcher'ın "📱 Telefondan kumanda" sayfasını gösterir. Eşleşme bağlantısı
 * (http://IP:PORT/#t=ANAHTAR) QR koddan okunur ya da yapıştırılır ve yalnızca bu cihazda saklanır.
 * Sayfa anahtarı adres çubuğundan siler; uygulama her açılışta bağlantıyı yeniden verir.
 */
class MainActivity : AppCompatActivity() {

    private lateinit var web: WebView
    private lateinit var pairPanel: View
    private lateinit var errorPanel: View
    private lateinit var urlInput: EditText
    private lateinit var errorText: TextView

    private val prefs by lazy { getSharedPreferences("remote", MODE_PRIVATE) }

    private val scanner = registerForActivityResult(ScanContract()) { result ->
        result.contents?.let { pairWith(it) }
    }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        web = findViewById(R.id.web)
        pairPanel = findViewById(R.id.pair_panel)
        errorPanel = findViewById(R.id.error_panel)
        urlInput = findViewById(R.id.url_input)
        errorText = findViewById(R.id.error_text)

        web.settings.javaScriptEnabled = true
        web.settings.domStorageEnabled = true
        web.settings.userAgentString = web.settings.userAgentString + " CustomLauncherApp/" + BuildConfigVersion.name(this)
        web.addJavascriptInterface(Bridge(), "AndroidApp")
        web.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                val target = request.url
                val home = Uri.parse(savedUrl() ?: return false)
                if (target.host == home.host && target.port == home.port) return false
                // Başka sitelere giden bağlantılar (ör. GitHub) tarayıcıda açılsın
                startActivity(Intent(Intent.ACTION_VIEW, target))
                return true
            }

            override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
                if (request.isForMainFrame) showError()
            }
        }

        findViewById<Button>(R.id.scan_button).setOnClickListener { startScan() }
        findViewById<Button>(R.id.paste_button).setOnClickListener { pasteFromClipboard() }
        findViewById<Button>(R.id.connect_button).setOnClickListener { pairWith(urlInput.text.toString()) }
        findViewById<Button>(R.id.retry_button).setOnClickListener { load() }
        findViewById<Button>(R.id.repair_button).setOnClickListener { repair() }

        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (web.visibility == View.VISIBLE && web.canGoBack()) web.goBack() else finish()
            }
        })

        if (savedUrl() == null) showPair() else load()
    }

    // ---------------------------------------------------------------- //
    // Eşleşme
    // ---------------------------------------------------------------- //
    private fun savedUrl(): String? = prefs.getString("url", null)

    private fun startScan() {
        scanner.launch(
            ScanOptions()
                .setDesiredBarcodeFormats(ScanOptions.QR_CODE)
                .setPrompt(getString(R.string.scan_prompt))
                .setBeepEnabled(false)
                .setOrientationLocked(false)
        )
    }

    private fun pasteFromClipboard() {
        val clip = getSystemService(ClipboardManager::class.java)?.primaryClip
        val text = clip?.takeIf { it.itemCount > 0 }?.getItemAt(0)?.coerceToText(this)?.toString()
        if (text.isNullOrBlank()) {
            Toast.makeText(this, R.string.clipboard_empty, Toast.LENGTH_SHORT).show()
        } else {
            urlInput.setText(text.trim())
        }
    }

    private fun pairWith(raw: String) {
        val url = PairingLink.normalize(raw)
        if (url == null) {
            Toast.makeText(this, R.string.invalid_link, Toast.LENGTH_LONG).show()
            return
        }
        prefs.edit().putString("url", url).apply()
        urlInput.text = null
        load()
    }

    private fun repair() {
        prefs.edit().remove("url").apply()
        web.clearHistory()
        web.loadUrl("about:blank")
        showPair()
    }

    // ---------------------------------------------------------------- //
    // Görünümler
    // ---------------------------------------------------------------- //
    private fun load() {
        val url = savedUrl() ?: return showPair()
        pairPanel.visibility = View.GONE
        errorPanel.visibility = View.GONE
        web.visibility = View.VISIBLE
        web.loadUrl(url)
    }

    private fun showPair() {
        web.visibility = View.GONE
        errorPanel.visibility = View.GONE
        pairPanel.visibility = View.VISIBLE
    }

    private fun showError() {
        val host = savedUrl()?.let { Uri.parse(it).host } ?: "-"
        errorText.text = getString(R.string.error_text, host)
        web.visibility = View.GONE
        pairPanel.visibility = View.GONE
        errorPanel.visibility = View.VISIBLE
    }

    /** Sayfadaki JavaScript'e açılan tek işlev: "Yeniden eşleştir". */
    inner class Bridge {
        @JavascriptInterface
        fun repair() {
            runOnUiThread { this@MainActivity.repair() }
        }
    }
}

/** Eşleşme bağlantısı: http(s)://ana-bilgisayar:port/…#t=ANAHTAR (anahtar en az 16 karakter). */
object PairingLink {
    private val TOKEN = Regex("[#&]t=([A-Za-z0-9_-]{16,})")

    fun normalize(raw: String): String? {
        val text = raw.trim()
        val uri = runCatching { Uri.parse(text) }.getOrNull() ?: return null
        if (uri.scheme != "http" && uri.scheme != "https") return null
        if (uri.host.isNullOrBlank()) return null
        val token = TOKEN.find(text)?.groupValues?.get(1) ?: return null
        val port = if (uri.port > 0) ":${uri.port}" else ""
        return "${uri.scheme}://${uri.host}$port/#t=$token"
    }
}

/** Sürüm adı (BuildConfig'e bağımlı olmadan, paket bilgisinden). */
object BuildConfigVersion {
    fun name(activity: AppCompatActivity): String =
        runCatching { activity.packageManager.getPackageInfo(activity.packageName, 0).versionName }.getOrNull() ?: "?"
}
