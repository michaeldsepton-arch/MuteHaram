package com.muteharam.player

import android.app.Activity
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.net.Uri
import android.os.Build
import android.provider.Settings
import android.widget.Toast
import java.net.HttpURLConnection
import java.net.URL

/**
 * "Update app": takes the newest tablet app that GitHub built (the releases called build-N) and installs it over
 * this one, keeping the settings. Android only accepts it as an update when it is signed with the same key, so
 * every GitHub build signs with one fixed key (see player/build.gradle.kts).
 */
object Updater {
    private const val RELEASES = "https://api.github.com/repos/michaeldsepton-arch/MuteHaram/releases?per_page=15"
    private const val ASSET = "player-debug.apk"

    fun thisBuild(): Int = BuildConfig.BUILD_NUMBER

    /** Checks and, if there is a newer build, downloads and installs it. say() shows short progress messages. */
    fun run(activity: Activity, say: (String) -> Unit) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && !activity.packageManager.canRequestPackageInstalls()) {
            say("Allow MuteHaram to install updates (the switch on the next screen), then press Update app again.")
            activity.startActivity(
                Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:" + activity.packageName))
            )
            return
        }
        say("Looking for a newer version ...")
        Thread {
            try {
                val (build, url) = newest()
                if (url == null || build <= thisBuild()) {
                    activity.runOnUiThread { say("You have the newest version (build " + thisBuild() + ").") }
                    return@Thread
                }
                activity.runOnUiThread { say("Downloading build " + build + " ...") }
                install(activity, url)
                activity.runOnUiThread { say("Build " + build + " downloaded: confirm the update on the next screen.") }
            } catch (e: Exception) {
                activity.runOnUiThread { say("Could not update: " + (e.message ?: e.javaClass.simpleName)) }
            }
        }.start()
    }

    private fun get(url: String): HttpURLConnection {
        val c = URL(url).openConnection() as HttpURLConnection
        c.connectTimeout = 15000
        c.readTimeout = 60000
        c.instanceFollowRedirects = true
        c.setRequestProperty("Accept", "application/vnd.github+json")
        c.setRequestProperty("User-Agent", "MuteHaram-player")
        if (c.responseCode !in 200..299) throw java.io.IOException("GitHub answered " + c.responseCode)
        return c
    }

    /** (newest build number, its app's download address) */
    private fun newest(): Pair<Int, String?> {
        val text = get(RELEASES).inputStream.bufferedReader().use { it.readText() }
        val arr = org.json.JSONArray(text)
        var best = -1
        var bestUrl: String? = null
        for (i in 0 until arr.length()) {
            val r = arr.getJSONObject(i)
            val n = Regex("""^build-(\d+)$""").find(r.optString("tag_name"))?.groupValues?.get(1)?.toInt() ?: continue
            val assets = r.optJSONArray("assets") ?: continue
            for (j in 0 until assets.length()) {
                val a = assets.getJSONObject(j)
                if (a.optString("name") == ASSET && n > best) {
                    best = n
                    bestUrl = a.optString("browser_download_url")
                }
            }
        }
        return Pair(best, bestUrl)
    }

    private fun install(ctx: Context, url: String) {
        val pi = ctx.packageManager.packageInstaller
        val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL)
        params.setAppPackageName(ctx.packageName)
        val id = pi.createSession(params)
        pi.openSession(id).use { s ->
            val c = get(url)
            val len = c.contentLengthLong
            c.inputStream.use { input ->
                s.openWrite("update.apk", 0, if (len > 0) len else -1).use { out ->
                    input.copyTo(out, 1 shl 16)
                    s.fsync(out)
                }
            }
            val flags = PendingIntent.FLAG_UPDATE_CURRENT or
                (if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) PendingIntent.FLAG_MUTABLE else 0)
            val done = PendingIntent.getBroadcast(ctx, id, Intent(ctx, UpdateReceiver::class.java), flags)
            s.commit(done.intentSender)
        }
    }
}

/** Android's answer to the install: show its confirm screen, or say why it failed. */
class UpdateReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        when (val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)) {
            PackageInstaller.STATUS_PENDING_USER_ACTION -> {
                @Suppress("DEPRECATION")
                val confirm = intent.getParcelableExtra<Intent>(Intent.EXTRA_INTENT) ?: return
                confirm.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                context.startActivity(confirm)
            }
            PackageInstaller.STATUS_SUCCESS -> {}
            else -> {
                val why = if (status == PackageInstaller.STATUS_FAILURE_CONFLICT ||
                    status == PackageInstaller.STATUS_FAILURE_INCOMPATIBLE)
                    "this copy was signed differently. Uninstall MuteHaram once and install the newest one; " +
                        "after that, Update app works."
                else intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE) ?: "status $status"
                Toast.makeText(context, "Update failed: $why", Toast.LENGTH_LONG).show()
            }
        }
    }
}
