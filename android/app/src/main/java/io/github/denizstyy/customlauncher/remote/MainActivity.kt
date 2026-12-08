package io.github.denizstyy.customlauncher.remote

import android.Manifest
import android.annotation.SuppressLint
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.pm.PackageManager
import android.os.Build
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
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import kotlin.concurrent.thread
import androidx.activity.OnBackPressedCallback
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.app.ActivityCompat
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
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
        setupNotifications()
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
        checkForUpdate()
    }

    // ---------------------------------------------------------------- //
    // Güncelleme denetimi (günde en fazla bir kez)
    // ---------------------------------------------------------------- //
    private fun checkForUpdate() {
        val now = System.currentTimeMillis()
        if (now - prefs.getLong("update_checked", 0) < UPDATE_INTERVAL_MS) return
        thread(isDaemon = true, name = "update-check") {
            val latest = runCatching { UpdateInfo.fetch(UPDATE_JSON_URL) }.getOrNull() ?: return@thread
            prefs.edit().putLong("update_checked", now).apply()
            if (latest.versionCode <= currentVersionCode()) return@thread
            if (prefs.getLong("update_skipped", 0) == latest.versionCode) return@thread
            runOnUiThread { offerUpdate(latest) }
        }
    }

    private fun currentVersionCode(): Long {
        val info = packageManager.getPackageInfo(packageName, 0)
        @Suppress("DEPRECATION")
        return if (android.os.Build.VERSION.SDK_INT >= 28) info.longVersionCode else info.versionCode.toLong()
    }

    private fun offerUpdate(latest: UpdateInfo) {
        if (isFinishing) return
        AlertDialog.Builder(this)
            .setTitle(getString(R.string.update_title, latest.versionName))
            .setMessage(R.string.update_text)
            .setPositiveButton(R.string.update_download) { _, _ ->
                startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(latest.apkUrl)))
            }
            .setNeutralButton(R.string.update_skip) { _, _ ->
                prefs.edit().putLong("update_skipped", latest.versionCode).apply()
            }
            .setNegativeButton(R.string.update_later, null)
            .show()
    }

    companion object {
        private const val RELEASES = "https://github.com/Denizstyy/custom-launcher/releases/latest/download/"
        const val UPDATE_JSON_URL = RELEASES + "CustomLauncher-Remote-Android.json"
        const val APK_URL = RELEASES + "CustomLauncher-Remote-Android.apk"
        private const val UPDATE_INTERVAL_MS = 24L * 60 * 60 * 1000
        private const val CHANNEL_ID = "launcher"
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

    // ------------------------------------------------------------------ //
    // 🔔 Launcher bildirimleri (sayfa /api/events'ten okuyup notify() çağırır)
    // ------------------------------------------------------------------ //
    private var notifyId = 1000

    private fun setupNotifications() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val channel = NotificationChannel(CHANNEL_ID, getString(R.string.notif_channel), NotificationManager.IMPORTANCE_DEFAULT)
            getSystemService(NotificationManager::class.java).createNotificationChannel(channel)
        }
        if (Build.VERSION.SDK_INT >= 33 && !prefs.getBoolean("asked_notif", false) &&
            ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            prefs.edit().putBoolean("asked_notif", true).apply()
            ActivityCompat.requestPermissions(this, arrayOf(Manifest.permission.POST_NOTIFICATIONS), 7)
        }
    }

    private fun showNotification(title: String, text: String) {
        if (Build.VERSION.SDK_INT >= 33 &&
            ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            runOnUiThread { Toast.makeText(this, "$title — $text", Toast.LENGTH_SHORT).show() }
            return
        }
        val open = PendingIntent.getActivity(this, 0,
            Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val n = NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(R.mipmap.ic_launcher)
            .setContentTitle(title.take(120))
            .setContentText(text.take(400))
            .setStyle(NotificationCompat.BigTextStyle().bigText(text.take(400)))
            .setContentIntent(open)
            .setAutoCancel(true)
            .build()
        try {
            NotificationManagerCompat.from(this).notify(notifyId++, n)
        } catch (e: SecurityException) {
            // izin o arada geri alınmış olabilir
        }
    }

    /** Sayfadaki JavaScript'e açılan işlevler: "Yeniden eşleştir" ve bildirim göster. */
    inner class Bridge {
        @JavascriptInterface
        fun repair() {
            runOnUiThread { this@MainActivity.repair() }
        }

        @JavascriptInterface
        fun notify(title: String, text: String) {
            showNotification(title, text)
        }
    }
}

/** Yayındaki son APK'nın sürümü (CI her sürümde CustomLauncher-Remote-Android.json üretir). */
data class UpdateInfo(val versionCode: Long, val versionName: String, val apkUrl: String) {
    companion object {
        fun parse(json: String): UpdateInfo {
            val o = JSONObject(json)
            return UpdateInfo(o.getLong("versionCode"), o.getString("versionName"),
                o.optString("apkUrl").ifBlank { MainActivity.APK_URL })
        }

        fun fetch(url: String): UpdateInfo {
            val conn = URL(url).openConnection() as HttpURLConnection
            conn.instanceFollowRedirects = true
            conn.connectTimeout = 10_000
            conn.readTimeout = 10_000
            conn.setRequestProperty("User-Agent", "CustomLauncherApp")
            try {
                if (conn.responseCode != 200) error("HTTP ${conn.responseCode}")
                return parse(conn.inputStream.bufferedReader().use { it.readText() })
            } finally {
                conn.disconnect()
            }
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
