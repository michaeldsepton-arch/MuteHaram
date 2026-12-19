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
 * Updates from inside the app: finds the newest tablet app that GitHub built (releases called build-N), downloads
 * it and installs it over this one (settings kept). No browser, no GitHub page.
 *
 * Android asks "Update this app?" the first time. From Android 12 on, once this app has installed itself, later
 * updates go through without that question (USER_ACTION_NOT_REQUIRED), and the app opens again on the new build.
 * Every GitHub build is signed with one fixed key (player/build.gradle.kts), or Android would refuse the update.
 */
object Updater {
    private const val RELEASES = "https://api.github.com/repos/michaeldsepton-arch/MuteHaram/releases?per_page=15"
    private const val ASSET = "player-debug.apk"

    fun thisBuild(): Int = BuildConfig.BUILD_NUMBER

    /** done(newest build, its download address or null, error or null), called on a background thread. */
    fun check(done: (Int, String?, String?) -> Unit) {
        Thread {
            try {
                val (b, u) = newest()
                done(b, u, null)
            } catch (e: Exception) {
                done(-1, null, e.message ?: e.javaClass.simpleName)
            }
        }.start()
    }

    fun mayInstall(activity: Activity): Boolean =
        Build.VERSION.SDK_INT < Build.VERSION_CODES.O || activity.packageManager.canRequestPackageInstalls()

    /** Android's own switch "Allow from this source" for MuteHaram (needed once). */
    fun askToAllow(activity: Activity) {
        activity.startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:" + activity.packageName)))
    }

    /** Downloads and hands the app to Android's installer. progress(0..100); done(error or null) once handed over. */
    fun install(ctx: Context, url: String, progress: (Int) -> Unit, done: (String?) -> Unit) {
        Thread {
            try {
                val pi = ctx.packageManager.packageInstaller
                val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL)
                params.setAppPackageName(ctx.packageName)
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                    params.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED)
                }
                val id = pi.createSession(params)
                pi.openSession(id).use { s ->
                    val c = get(url)
                    val len = c.contentLengthLong
                    c.inputStream.use { input ->
                        s.openWrite("update.apk", 0, if (len > 0) len else -1).use { out ->
                            val buf = ByteArray(1 shl 16)
                            var total = 0L
                            var last = -1
                            while (true) {
                                val n = input.read(buf)
                                if (n < 0) break
                                out.write(buf, 0, n)
                                total += n
                                if (len > 0) {
                                    val pct = (total * 100 / len).toInt()
                                    if (pct != last) { last = pct; progress(pct) }
                                }
                            }
                            s.fsync(out)
                        }
                    }
                    val flags = PendingIntent.FLAG_UPDATE_CURRENT or
                        (if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) PendingIntent.FLAG_MUTABLE else 0)
                    val answer = PendingIntent.getBroadcast(ctx, id, Intent(ctx, UpdateReceiver::class.java), flags)
                    s.commit(answer.intentSender)
                }
                done(null)
            } catch (e: Exception) {
                done(e.message ?: e.javaClass.simpleName)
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
}

/** Android's answer to the install: show its question if it has one, or say why it failed. */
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
                        "after that, updating works."
                else intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE) ?: "status $status"
                Toast.makeText(context, "Update failed: $why", Toast.LENGTH_LONG).show()
            }
        }
    }
}

/** After an update: open the app again on the new build (Android may not allow it on every version). */
class UpdatedReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_MY_PACKAGE_REPLACED) return
        val open = context.packageManager.getLaunchIntentForPackage(context.packageName) ?: return
        open.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        try {
            context.startActivity(open)
        } catch (_: Exception) {
        }
    }
}
