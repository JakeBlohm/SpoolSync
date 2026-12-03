package com.spoolsync.app

import android.content.Context
import android.content.SharedPreferences

object Prefs {
    private const val NAME = "spoolsync"
    private const val KEY_WEB_URL = "web_url"

    fun get(context: Context): SharedPreferences =
        context.getSharedPreferences(NAME, Context.MODE_PRIVATE)

    fun save(context: Context, url: String, token: String) {
        get(context).edit()
            .putString("url", url)
            .putString("token", token)
            .apply()
    }

    fun url(context: Context): String =
        get(context).getString("url", "") ?: ""

    fun token(context: Context): String =
        get(context).getString("token", "") ?: ""

    fun webUrl(context: Context): String =
        get(context).getString(KEY_WEB_URL, "")?.takeIf { it.isNotBlank() } ?: url(context)

    /** Phone notifications (NotifyService). On unless switched off in the app's settings. */
    fun notifications(context: Context): Boolean = get(context).getBoolean("notifications", true)

    fun setNotifications(context: Context, on: Boolean) {
        get(context).edit().putBoolean("notifications", on).apply()
    }

    fun saveWebUrl(context: Context, value: String) {
        get(context).edit()
            .putString(KEY_WEB_URL, value)
            .apply()
    }
}
