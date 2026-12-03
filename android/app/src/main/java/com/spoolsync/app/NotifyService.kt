package com.spoolsync.app

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import kotlinx.serialization.decodeFromString
import java.net.HttpURLConnection
import java.net.URL

/**
 * Keeps a long-poll open to SpoolSync's /api/notifications and shows each alert as an Android
 * notification. Runs as a foreground service (a quiet "Watching the printer" notification) so
 * Android doesn't stop it; off the home network it just retries quietly.
 */
class NotifyService : Service() {
    @Volatile private var running = false
    private var worker: Thread? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        createChannels(this)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (!Prefs.notifications(this) || Prefs.url(this).isBlank()) {
            stopSelf()
            return START_NOT_STICKY
        }
        val type = if (Build.VERSION.SDK_INT >= 34) ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE else 0
        ServiceCompat.startForeground(this, ONGOING_ID, ongoing(this), type)
        if (worker == null) {
            running = true
            worker = Thread({ loop() }, "spoolsync-notify").also { it.isDaemon = true; it.start() }
        }
        return START_STICKY
    }

    override fun onDestroy() {
        running = false
        worker?.interrupt()
        worker = null
        super.onDestroy()
    }

    private fun loop() {
        val cursor = NotifyCursor()
        var backoff = 5_000L
        while (running) {
            try {
                val base = Prefs.url(this)
                val feed = poll(cursor.url(base, if (cursor.after < 0) 0 else 45), Prefs.token(this))
                for (n in cursor.accept(feed)) show(n, base)
                backoff = 5_000L
            } catch (e: InterruptedException) {
                return
            } catch (e: Exception) {
                try {
                    Thread.sleep(backoff)
                } catch (_: InterruptedException) {
                    return
                }
                backoff = minOf(backoff * 2, 120_000L)
            }
        }
    }

    private fun poll(url: String, token: String): NotificationFeed {
        val c = URL(url).openConnection() as HttpURLConnection
        try {
            c.connectTimeout = 10_000
            c.readTimeout = 60_000
            if (token.isNotEmpty()) c.setRequestProperty("Authorization", "Bearer $token")
            val code = c.responseCode
            if (code !in 200..299) throw IllegalStateException("HTTP $code")
            val text = c.inputStream.use { it.readBytes().toString(Charsets.UTF_8) }
            return ApiJson.decodeFromString<NotificationFeed>(text)
        } finally {
            c.disconnect()
        }
    }

    private fun show(n: AppNotification, base: String) {
        val open = Intent(this, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
            .putExtra(MainActivity.EXTRA_OPEN_URL, pageUrl(Prefs.webUrl(this).ifBlank { base }, n.url))
        val pi = PendingIntent.getActivity(
            this, n.id, open, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        val notification = NotificationCompat.Builder(this, ALERTS)
            .setSmallIcon(android.R.drawable.stat_notify_more)
            .setContentTitle(n.title)
            .setContentText(n.body)
            .setStyle(NotificationCompat.BigTextStyle().bigText(n.body))
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setAutoCancel(true)
            .setContentIntent(pi)
            .build()
        try {
            NotificationManagerCompat.from(this).notify(1000 + (n.id % 100_000), notification)
        } catch (_: SecurityException) {
            // notifications permission not granted
        }
    }

    companion object {
        private const val ALERTS = "alerts"
        private const val WATCHING = "watching"
        private const val ONGOING_ID = 1

        fun createChannels(context: Context) {
            if (Build.VERSION.SDK_INT < 26) return
            val nm = context.getSystemService(NotificationManager::class.java) ?: return
            nm.createNotificationChannel(
                NotificationChannel(ALERTS, "Printer alerts", NotificationManager.IMPORTANCE_HIGH).apply {
                    description = "Print finished or failed, spool low, CFS problems"
                }
            )
            nm.createNotificationChannel(
                NotificationChannel(WATCHING, "Watching the printer", NotificationManager.IMPORTANCE_MIN).apply {
                    description = "Shown while the app keeps listening for alerts. You can hide this channel."
                    setShowBadge(false)
                }
            )
        }

        private fun ongoing(context: Context) = NotificationCompat.Builder(context, WATCHING)
            .setSmallIcon(android.R.drawable.stat_notify_sync_noanim)
            .setContentTitle("SpoolSync")
            .setContentText("Listening for printer alerts")
            .setOngoing(true)
            .setPriority(NotificationCompat.PRIORITY_MIN)
            .setContentIntent(
                PendingIntent.getActivity(
                    context, 0, Intent(context, MainActivity::class.java),
                    PendingIntent.FLAG_IMMUTABLE
                )
            )
            .build()

        /** Starts or stops the service to match the app setting. */
        fun sync(context: Context) {
            val intent = Intent(context, NotifyService::class.java)
            if (Prefs.notifications(context) && Prefs.url(context).isNotBlank()) {
                try {
                    ContextCompat.startForegroundService(context, intent)
                } catch (_: Exception) {
                    // not allowed to start from the background right now; the app starts it on next open
                }
            } else {
                context.stopService(intent)
            }
        }
    }
}

/** Starts the notification service after the phone restarts or the app updates. */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action == Intent.ACTION_BOOT_COMPLETED || intent.action == Intent.ACTION_MY_PACKAGE_REPLACED) {
            NotifyService.sync(context)
        }
    }
}
