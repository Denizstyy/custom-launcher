package io.github.denizstyy.customlauncher.remote

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.view.View
import android.widget.RemoteViews
import android.widget.Toast
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import kotlin.concurrent.thread

/**
 * 📱 Ana ekran widget'ı: bilgisayardaki ilk 4 grubu (mod / profil) tek dokunuşla başlatır ya da durdurur.
 * Grup yoksa favori kartlar gösterilir. Seçili bilgisayar uygulamadaki eşleşmedir.
 */
class GroupsWidget : AppWidgetProvider() {

    override fun onUpdate(context: Context, manager: AppWidgetManager, ids: IntArray) {
        refresh(context, manager, ids)
    }

    override fun onReceive(context: Context, intent: Intent) {
        super.onReceive(context, intent)
        when (intent.action) {
            ACTION_RUN -> {
                val kind = intent.getStringExtra("kind") ?: return
                val id = intent.getStringExtra("id") ?: return
                val verb = intent.getStringExtra("verb") ?: "start"
                val pending = goAsync()
                thread(isDaemon = true) {
                    val ok = runCatching {
                        post(context, if (kind == "group") "/api/group" else "/api/action",
                            JSONObject().put("id", id).put("action", verb).toString())
                    }.getOrDefault(false)
                    android.os.Handler(context.mainLooper).post {
                        Toast.makeText(context, if (ok) R.string.widget_sent else R.string.widget_failed, Toast.LENGTH_SHORT).show()
                    }
                    Thread.sleep(1500)
                    refreshAll(context)
                    pending.finish()
                }
            }
            ACTION_REFRESH -> refreshAll(context)
        }
    }

    companion object {
        const val ACTION_RUN = "io.github.denizstyy.customlauncher.remote.WIDGET_RUN"
        const val ACTION_REFRESH = "io.github.denizstyy.customlauncher.remote.WIDGET_REFRESH"
        private val BUTTONS = intArrayOf(R.id.w_btn1, R.id.w_btn2, R.id.w_btn3, R.id.w_btn4)

        fun refreshAll(context: Context) {
            val manager = AppWidgetManager.getInstance(context)
            val ids = manager.getAppWidgetIds(ComponentName(context, GroupsWidget::class.java))
            if (ids.isNotEmpty()) refresh(context, manager, ids)
        }

        private fun pairing(context: Context): Pair<String, String>? {
            val url = context.getSharedPreferences("remote", Context.MODE_PRIVATE).getString("url", null) ?: return null
            val u = Uri.parse(url)
            val token = Regex("[#&]t=([A-Za-z0-9_-]{16,})").find(url)?.groupValues?.get(1) ?: return null
            val port = if (u.port > 0) ":${u.port}" else ""
            return "${u.scheme}://${u.host}$port" to token
        }

        private fun request(context: Context, path: String, body: String?): String? {
            val (base, token) = pairing(context) ?: return null
            val conn = URL(base + path).openConnection() as HttpURLConnection
            conn.connectTimeout = 4000
            conn.readTimeout = 6000
            conn.setRequestProperty("X-Token", token)
            try {
                if (body != null) {
                    conn.requestMethod = "POST"
                    conn.doOutput = true
                    conn.setRequestProperty("Content-Type", "application/json")
                    conn.outputStream.use { it.write(body.toByteArray()) }
                }
                if (conn.responseCode != 200) return null
                return conn.inputStream.bufferedReader().use { it.readText() }
            } finally {
                conn.disconnect()
            }
        }

        private fun post(context: Context, path: String, body: String): Boolean =
            request(context, path, body)?.let { JSONObject(it).optBoolean("ok") } ?: false

        private fun refresh(context: Context, manager: AppWidgetManager, ids: IntArray) {
            thread(isDaemon = true) {
                val views = RemoteViews(context.packageName, R.layout.widget_groups)
                val open = PendingIntent.getActivity(context, 0, Intent(context, MainActivity::class.java),
                    PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
                views.setOnClickPendingIntent(R.id.w_title, open)
                val refresh = PendingIntent.getBroadcast(context, 1,
                    Intent(context, GroupsWidget::class.java).setAction(ACTION_REFRESH),
                    PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
                views.setOnClickPendingIntent(R.id.w_refresh, refresh)

                val data = runCatching { request(context, "/api/items", null)?.let { JSONObject(it) } }.getOrNull()
                val entries = mutableListOf<Triple<String, String, Boolean>>()   // (tür, kimlik|ad, çalışıyor)
                val labels = mutableListOf<String>()
                if (data != null) {
                    val groups = data.optJSONArray("groups")
                    if (groups != null) {
                        for (i in 0 until minOf(groups.length(), 4)) {
                            val g = groups.getJSONObject(i)
                            entries.add(Triple("group", g.getString("id"), g.optBoolean("running")))
                            labels.add((if (g.optBoolean("running")) "■ " else g.optString("icon", "▶") + " ") + g.getString("name"))
                        }
                    }
                    val items = data.optJSONArray("items")
                    if (items != null) {
                        for (i in 0 until items.length()) {
                            if (entries.size >= 4) break
                            val it = items.getJSONObject(i)
                            if (!it.optBoolean("favorite") || !it.optBoolean("available")) continue
                            entries.add(Triple("item", it.getString("id"), it.optBoolean("running")))
                            labels.add((if (it.optBoolean("running")) "■ " else it.optString("icon", "▶") + " ") + it.getString("name"))
                        }
                    }
                }
                views.setTextViewText(R.id.w_title, if (data == null) context.getString(R.string.widget_offline)
                    else "Custom Launcher · ${Computers.nameOf(pairing(context)?.first ?: "")}")
                BUTTONS.forEachIndexed { i, btn ->
                    if (i < entries.size) {
                        val (kind, id, running) = entries[i]
                        views.setViewVisibility(btn, View.VISIBLE)
                        views.setTextViewText(btn, labels[i])
                        val run = Intent(context, GroupsWidget::class.java).setAction(ACTION_RUN)
                            .putExtra("kind", kind).putExtra("id", id).putExtra("verb", if (running) "stop" else "start")
                        views.setOnClickPendingIntent(btn, PendingIntent.getBroadcast(context, 10 + i, run,
                            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT))
                    } else {
                        views.setViewVisibility(btn, View.GONE)
                    }
                }
                views.setViewVisibility(R.id.w_empty, if (data != null && entries.isEmpty()) View.VISIBLE else View.GONE)
                manager.updateAppWidget(ids, views)
            }
        }
    }
}
