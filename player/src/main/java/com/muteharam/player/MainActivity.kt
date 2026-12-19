package com.muteharam.player

import android.app.AlertDialog
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.content.res.ColorStateList
import android.widget.ImageView
import android.widget.ProgressBar
import android.net.Uri
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.text.InputType
import android.text.SpannableStringBuilder
import android.text.Spanned
import android.text.style.ForegroundColorSpan
import android.text.style.RelativeSizeSpan
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.common.TrackSelectionOverride
import androidx.media3.common.Tracks
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.DefaultDataSource
import androidx.media3.datasource.DefaultHttpDataSource
import androidx.media3.datasource.HttpDataSource
import androidx.media3.exoplayer.DefaultLoadControl
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.analytics.AnalyticsListener
import androidx.media3.exoplayer.source.LoadEventInfo
import androidx.media3.exoplayer.source.MediaLoadData
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.exoplayer.source.MergingMediaSource
import androidx.media3.exoplayer.source.ProgressiveMediaSource
import androidx.media3.common.text.Cue
import androidx.media3.ui.CaptionStyleCompat
import androidx.media3.ui.PlayerView
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder

/**
 * MuteHaram Player: plays what the PC offers (on the PC: "Send to the tablet"). The picture comes
 * straight from the website; the sound is the music-free audio the PC serves over Wi-Fi. Pause,
 * seek and captions work here on the tablet.
 */
private val LEVEL_NAMES = mapOf(
    "auto" to "Auto", "normal" to "Normal", "strong" to "Strong", "strongest" to "Strongest (speech only)"
)

private val SUBS_NAMES = mapOf("site" to "Website", "own" to "MuteHaram", "off" to "Off")

// the logo's colours
private const val NAVY_DEEP = 0xFF040E19.toInt()
private const val NAVY = 0xFF0A1F33.toInt()
private const val TEAL_DEEP = 0xFF15524F.toInt()
private const val TEAL = 0xFF4FA89A.toInt()
private const val TEAL_DIM = 0x664FA89A
private const val CREAM = 0xFFF2ECE2.toInt()
private const val MUTED = 0xFFA9B8C2.toInt()
private const val WARN = 0xFFE0A458.toInt()

@UnstableApi
class MainActivity : AppCompatActivity() {
    private lateinit var playerView: PlayerView
    private lateinit var status: TextView
    private lateinit var home: FrameLayout
    private lateinit var homeTitle: TextView
    private lateinit var homeDetail: TextView
    private lateinit var homeDot: View
    private lateinit var homeBar: ProgressBar
    private lateinit var homeCard: LinearLayout
    private lateinit var homeFooter: TextView

    // Lowering the gaze: the parts of the film to cover (from the PC's scene check) and the on/off button
    private lateinit var gazeCover: FrameLayout
    private lateinit var gazeTitle: TextView
    private lateinit var gazeLine: TextView
    private lateinit var gazeButton: TextView
    @Volatile
    private var covers: DoubleArray = DoubleArray(0)       // start, end, start, end ... (seconds)
    @Volatile
    private var scannedTo = 0.0
    @Volatile
    private var scenesDone = true
    @Volatile
    private var hasScenes = false
    private var covering = false
    private var heldForCheck = false

    // how strict the music removal is (live cleaning): auto / normal / strong / strongest (speech only)
    private lateinit var levelButton: TextView
    @Volatile
    private var pcLevel = ""
    @Volatile
    private var levelBusy = false
    private var coverEnd = 0.0                              // where the covered part we are in ends (seconds)
    private var coverStartS = 0.0
    private lateinit var gazeSkip: TextView
    private lateinit var gazeSaid: TextView                 // subtitles while covered (people may still be talking)
    private lateinit var gazeSaidBox: LinearLayout
    private val said = ArrayList<String>()                  // the website's subtitles while covered
    // MuteHaram's own subtitles (made on the PC with Cohere): the whole film when chosen, else the covered parts
    @Volatile
    private var madeStart = DoubleArray(0)
    @Volatile
    private var madeEnd = DoubleArray(0)
    @Volatile
    private var madeText: List<String> = emptyList()
    @Volatile
    private var madeFor = -1L                               // which film they belong to
    private var shownMade = -1
    private var shownSub: String? = null                    // the subtitle on screen now (own subtitles)
    private lateinit var subsButton: TextView
    private lateinit var musicHereButton: TextView
    @Volatile
    private var toldPcSubs = ""                             // the choice the PC was last told
    @Volatile
    private var scenesNeed = 45.0                           // how far ahead the scene check must be (the PC says)
    @Volatile
    private var scenesRate = 0.0                            // how fast it goes (seconds of film per second)
    private var gazeStarted = false                         // the film has started (the first wait is "Getting ready")
    private lateinit var gazeProgress: TextView
    private var player: ExoPlayer? = null
    private lateinit var modeButton: TextView
    private lateinit var gearButton: TextView
    private var controlsVisible = true
    private var current: SessionInfo? = null
    private var curHost = ""
    private var curToken = ""

    @Volatile
    private var currentId = -1L

    // a session the PC prepared a while ago is only played when asked for (tap the message)
    @Volatile
    private var pendingOld: SessionInfo? = null

    @Volatile
    private var acceptedOldId = -1L

    @Volatile
    private var running = false

    // whether the film is playing, for the background check (the player itself may only be asked on the main thread)
    @Volatile
    private var playingNow = false

    // loading problems, sent to the PC with each check so its log shows what the tablet waited for
    @Volatile
    private var diag = ""
    private val loads = HashMap<String, LongArray>()   // "picture" / "PC sound" -> [loads, bytes, ms, errors]
    private var lastLoadError = ""
    private var stalls = 0
    private var stallInfo = ""

    // where the film was, so that after a playback problem it carries on from there (not from the beginning)
    @Volatile
    private var resumeId = -1L

    @Volatile
    private var resumeMs = 0L
    private var autoRetries = 0

    // a film that failed to play after the automatic retries: not started again by itself (the message stays up)
    @Volatile
    private var stoppedId = -1L
    private var pollFailures = 0
    @Volatile private var lastPollOkAt = 0L
    /** True while the "Waiting for the PC" panel is up over a paused film, so it can be taken away when the PC
     *  answers again or the film plays (it used to stay on screen for good). */
    @Volatile private var waitingShown = false
    private var lastRetryAt = 0L
    private val remember = object : Runnable {
        override fun run() {
            val p = player
            val s = current
            if (p != null && s != null && p.playbackState == Player.STATE_READY) {
                resumeId = s.id
                resumeMs = p.currentPosition
                prefs.edit().putLong("resumeId", resumeId).putLong("resumeMs", resumeMs).apply()
            }
            ui.postDelayed(this, 2000)
        }
    }
    private val ui = Handler(Looper.getMainLooper())

    // ------------------------------------------------------------------ look (the logo's colours)

    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()

    private fun pill(fill: Int, stroke: Int, radiusDp: Int = 22) = GradientDrawable().apply {
        setColor(fill)
        cornerRadius = dp(radiusDp).toFloat()
        setStroke(dp(1), stroke)
    }

    /** The screen while nothing plays: logo, name, and a card saying what is happening (the loading screen). */
    private fun buildHome(): FrameLayout {
        val bg = GradientDrawable(GradientDrawable.Orientation.TL_BR, intArrayOf(NAVY_DEEP, NAVY, TEAL_DEEP))
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
        }
        val logo = ImageView(this).apply {
            setImageResource(R.drawable.mh_logo)
            alpha = 0f
            scaleX = 0.85f
            scaleY = 0.85f
            animate().alpha(1f).scaleX(1f).scaleY(1f).setDuration(700).start()
        }
        col.addView(logo, LinearLayout.LayoutParams(dp(132), dp(132)))
        col.addView(TextView(this).apply {
            text = "MuteHaram"
            setTextColor(CREAM)
            textSize = 30f
            typeface = Typeface.create(Typeface.SERIF, Typeface.BOLD)
            letterSpacing = 0.04f
            gravity = Gravity.CENTER
        }, LinearLayout.LayoutParams(-2, -2).apply { topMargin = dp(14) })
        col.addView(TextView(this).apply {
            text = "Films and shows, without the music"
            setTextColor(TEAL)
            textSize = 15f
            gravity = Gravity.CENTER
        }, LinearLayout.LayoutParams(-2, -2).apply { topMargin = dp(4) })

        homeCard = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = pill(0xB3081A2B.toInt(), TEAL_DIM, 18)
            setPadding(dp(22), dp(18), dp(22), dp(18))
        }
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        homeDot = View(this).apply {
            background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(TEAL) }
        }
        row.addView(homeDot, LinearLayout.LayoutParams(dp(10), dp(10)).apply { rightMargin = dp(12) })
        homeTitle = TextView(this).apply {
            setTextColor(CREAM)
            textSize = 18f
            typeface = Typeface.DEFAULT_BOLD
            text = "Connecting to your PC …"
        }
        row.addView(homeTitle)
        homeCard.addView(row)
        homeDetail = TextView(this).apply {
            setTextColor(MUTED)
            textSize = 14f
            setLineSpacing(0f, 1.15f)
            visibility = View.GONE
        }
        homeCard.addView(homeDetail, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(8) })
        homeBar = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
            isIndeterminate = true
            indeterminateTintList = ColorStateList.valueOf(TEAL)
        }
        homeCard.addView(homeBar, LinearLayout.LayoutParams(-1, dp(6)).apply { topMargin = dp(14) })
        col.addView(homeCard, LinearLayout.LayoutParams(dp(520), -2).apply { topMargin = dp(30) })
        // the dot breathes while the screen is up
        homeDot.animate().alpha(0.35f).setDuration(900).withEndAction(object : Runnable {
            override fun run() {
                homeDot.animate().alpha(if (homeDot.alpha < 0.5f) 1f else 0.35f).setDuration(900).withEndAction(this).start()
            }
        }).start()

        homeFooter = TextView(this).apply {
            setTextColor(MUTED)
            textSize = 13f
            gravity = Gravity.CENTER
        }
        return FrameLayout(this).apply {
            background = bg
            addView(col, FrameLayout.LayoutParams(-2, -2, Gravity.CENTER))
            addView(homeFooter, FrameLayout.LayoutParams(-1, -2, Gravity.BOTTOM).apply { bottomMargin = dp(18) })
        }
    }

    /** Music slipped through: tell the PC where (it measures that spot and keeps the numbers, to improve the cleaning). */
    private fun reportMusic() {
        val p = player ?: return
        if (curHost.isEmpty()) return
        val pos = p.currentPosition
        val host = curHost
        val tok = curToken
        musicHereButton.text = "♪  Noted, thank you"
        musicHereButton.background = pill(0xCC15524F.toInt(), TEAL)
        ui.postDelayed({
            musicHereButton.text = "♪  Music here"
            musicHereButton.background = pill(0xCC081A2B.toInt(), TEAL_DIM)
        }, 2500)
        Thread {
            try {
                httpGet("http://" + host + ":47804/music_here?t=" + URLEncoder.encode(tok, "UTF-8") + "&pos=" + pos)
            } catch (_: Exception) {
                ui.post { musicHereButton.text = "♪  Could not reach the PC" }
            }
        }.start()
    }

    /** Next strictness: the PC cleans again from here, then the film restarts at the same spot with that sound. */
    private fun changeLevel() {
        if (player == null || current == null || levelBusy) return
        val keys = arrayOf("auto", "normal", "strong", "strongest")
        val labels = arrayOf("Auto  (as strict as each part needs)", "Normal  (music out; voices and effects stay)",
            "Strong  (a second model takes the music out)", "Strongest  (speech only)")
        AlertDialog.Builder(this, android.R.style.Theme_DeviceDefault_Dialog_Alert)
            .setTitle("Music removal")
            .setSingleChoiceItems(labels, keys.indexOf(pcLevel).coerceAtLeast(0)) { d, which ->
                d.dismiss()
                if (keys[which] != pcLevel) setLevel(keys[which])
            }
            .show()
    }

    /** The PC cleans again from here at the chosen strictness, then the film restarts at the same spot. */
    private fun setLevel(want: String) {
        val p = player ?: return
        val s = current ?: return
        if (levelBusy) return
        val pos = p.currentPosition
        levelBusy = true
        p.pause()
        setStatus("Music removal: " + LEVEL_NAMES[want] + "\nCleaning again from here, a few seconds ...")
        Thread {
            try {
                val url = "http://" + curHost + ":47804/level?t=" + URLEncoder.encode(curToken, "UTF-8") +
                    "&l=" + want + "&pos=" + pos
                val j = org.json.JSONObject(httpGet(url, readTimeoutMs = 180000))
                if (j.optBoolean("ok")) {
                    pcLevel = want
                    ui.post {
                        levelBusy = false
                        if (current === s) play(s.copy(startSeconds = pos / 1000.0), curHost, curToken)
                    }
                } else {
                    levelBusy = false
                    ui.post { p.play() }
                    setStatus("Could not change the music removal: " + j.optString("error"))
                }
            } catch (e: Exception) {
                levelBusy = false
                ui.post { p.play() }
                setStatus("Could not change the music removal (" + (e.message ?: e.javaClass.simpleName) + ")")
            }
        }.start()
    }

    private fun gazeOn() = prefs.getBoolean("gaze", true)

    // ------------------------------------------------------------------ subtitles

    private fun subsMode() = prefs.getString("subs", "site") ?: "site"

    /** The subtitles actually shown: "Website" when the site has no full subtitles for this film (none, or only a
     *  "forced" track with a few lines) shows MuteHaram's own instead. The choice itself stays "Website". */
    private fun shownSubs(): String {
        val m = subsMode()
        return if (m == "site" && current?.siteSubsFull == false) "own" else m
    }

    /** The Subtitles button: the website's / MuteHaram's own (the PC makes them for the whole film) / off. */
    private fun chooseSubs() {
        val keys = arrayOf("site", "own", "off")
        val labels = arrayOf("Website's subtitles  (when the website has them)",
            "MuteHaram's own  (made on the PC with Cohere, for every film)", "Off")
        AlertDialog.Builder(this, android.R.style.Theme_DeviceDefault_Dialog_Alert)
            .setTitle("Subtitles")
            .setSingleChoiceItems(labels, keys.indexOf(subsMode()).coerceAtLeast(0)) { d, which ->
                prefs.edit().putString("subs", keys[which]).apply()
                d.dismiss()
                applySubs()
                refreshOverlay()
                if (keys[which] == "own" && madeText.isEmpty()) setStatus("MuteHaram is making the subtitles: they appear in a moment")
            }
            .show()
    }

    /** The website's subtitle track on or off; the PC told whether to make its own for the whole film. */
    private fun applySubs() {
        val p = player
        val m = subsMode()
        val shown = shownSubs()
        if (p != null) {
            p.trackSelectionParameters = p.trackSelectionParameters.buildUpon()
                .setTrackTypeDisabled(C.TRACK_TYPE_TEXT, shown != "site")
                .build()
            if (shown != "own") {
                shownSub = null
                playerView.subtitleView?.setCues(emptyList())
            }
        }
        if (m != toldPcSubs && curHost.isNotEmpty()) {
            val host = curHost
            val tok = curToken
            Thread {
                try {
                    httpGet("http://" + host + ":47804/subs?t=" + URLEncoder.encode(tok, "UTF-8") + "&m=" + m)
                    toldPcSubs = m
                } catch (_: Exception) {
                }
            }.start()
        }
    }

    /** MuteHaram's own subtitles, shown like a film's (the same look as the website's). */
    private fun showOwnSubs() {
        val p = player ?: return
        if (shownSubs() != "own" || covering) {
            if (shownSub != null) {
                shownSub = null
                playerView.subtitleView?.setCues(emptyList())
            }
            return
        }
        val t = p.currentPosition / 1000.0
        val st = madeStart
        val en = madeEnd
        val tx = madeText
        // the last line that started (they are sorted by start)
        var lo = 0
        var hi = minOf(st.size, en.size, tx.size) - 1
        var k = -1
        while (lo <= hi) {
            val mid = (lo + hi) / 2
            if (st[mid] <= t) { k = mid; lo = mid + 1 } else hi = mid - 1
        }
        val text = if (k >= 0 && t <= en[k] + 0.4) tx[k] else null
        if (text != shownSub) {
            shownSub = text
            playerView.subtitleView?.setCues(if (text == null) emptyList() else listOf(Cue.Builder().setText(text).build()))
        }
    }

    /** New subtitle lines from the PC (it sends the ones the tablet does not have yet). */
    private fun readMade(j: org.json.JSONObject, sessionId: Long) {
        val m = j.optJSONObject("made") ?: return
        if (madeFor != sessionId) {
            madeFor = sessionId
            madeStart = DoubleArray(0); madeEnd = DoubleArray(0); madeText = emptyList()
        }
        val from = m.optInt("from", 0)
        val arr = m.optJSONArray("lines") ?: return
        if (from != madeText.size || arr.length() == 0) return
        val n = madeText.size + arr.length()
        val st = madeStart.copyOf(n)
        val en = madeEnd.copyOf(n)
        val tx = ArrayList(madeText)
        for (k in 0 until arr.length()) {
            val r = arr.optJSONArray(k) ?: continue
            st[from + k] = r.optDouble(0)
            en[from + k] = r.optDouble(1)
            tx.add(r.optString(2))
        }
        // (a stretch transcribed later may land before lines already here: keep them sorted by start)
        val order = (0 until n).sortedBy { st[it] }
        madeStart = DoubleArray(n) { st[order[it]] }
        madeEnd = DoubleArray(n) { en[order[it]] }
        madeText = order.map { tx[it] }
    }

    private fun showGazeButton() {
        val on = gazeOn()
        gazeButton.text = if (on) "◉  Lowering the gaze: ON" else "○  Lowering the gaze: OFF"
        gazeButton.background = pill(if (on) 0xCC15524F.toInt() else 0xCC081A2B.toInt(), if (on) TEAL else TEAL_DIM)
    }

    private val gazeTimer = object : Runnable {
        override fun run() {
            checkGaze()
            showOwnSubs()
            ui.postDelayed(this, 250)
        }
    }

    /** Cover the picture and mute in the parts the PC's scene check found; while a live check is still behind
     *  playback, wait for it ("Checking the next scenes"). G-button OFF: nothing is covered. */
    private fun checkGaze() {
        val p = player
        if (p == null || !hasScenes || !gazeOn()) {
            if (covering || heldForCheck) {
                covering = false
                gazeCover.visibility = View.GONE
                gazeSaidBox.visibility = View.GONE
                gazeSkip.visibility = View.GONE
                p?.volume = 1f
                if (heldForCheck) {
                    heldForCheck = false
                    p?.play()
                }
            }
            return
        }
        val t = p.currentPosition / 1000.0
        // playback stays well behind the check: a scene is found a few seconds after it starts and covered from
        // before it (looking back + 5 s), so with less room the start of a scene could already have been seen.
        // (The PC already waits before it starts the film until the check is far enough ahead to stay ahead.)
        val want = maxOf(40.0, scenesNeed)
        if (!scenesDone && t > scannedTo - 15) {
            if (!heldForCheck && (p.isPlaying || p.playWhenReady)) {
                heldForCheck = true
                gazeSkip.visibility = View.GONE
                gazeSaidBox.visibility = View.GONE
                p.pause()
                gazeTitle.text = "Checking the next scenes …"
                gazeLine.text = "It carries on by itself"
                gazeCover.visibility = View.VISIBLE
            }
            if (heldForCheck) {
                val pct = ((scannedTo - t) / want * 100).toInt().coerceIn(0, 99)
                val left = if (scenesRate > 0) ((want - (scannedTo - t)) / scenesRate).toInt().coerceAtLeast(1) else -1
                gazeProgress.text = pct.toString() + " %" + (if (left > 0) "   ·   about " + clock(left) + " left" else "")
                gazeProgress.visibility = View.VISIBLE
            }
            return
        }
        if (heldForCheck && (scenesDone || scannedTo - t >= want)) {
            heldForCheck = false
            gazeProgress.visibility = View.GONE
            gazeCover.visibility = View.GONE
            p.play()
        }
        val c = covers
        var inside = false
        var i = 0
        while (i + 1 < c.size) {
            if (t >= c[i] && t <= c[i + 1]) { inside = true; break }
            i += 2
        }
        if (inside) {
            coverEnd = c[i + 1]
            coverStartS = c[i]
        }
        if (inside && !covering) {
            covering = true
            said.clear()
            gazeProgress.visibility = View.GONE
            showSaid()
            gazeTitle.text = "Lowering the gaze"
            gazeLine.text = "A scene is covered · the sound comes back by itself"
            gazeCover.visibility = View.VISIBLE
            gazeSaidBox.visibility = View.VISIBLE
            gazeSkip.visibility = View.VISIBLE
            p.volume = 0f
        } else if (!inside && covering) {
            covering = false
            gazeCover.visibility = View.GONE
            gazeSaidBox.visibility = View.GONE
            gazeSkip.visibility = View.GONE
            p.volume = 1f
        }
        if (covering) {
            var due = 0
            val st = madeStart
            for (k in st.indices) if (st[k] >= coverStartS - 1 && st[k] <= t + 0.3) due++
            if (due != shownMade) showSaid()
            val left = (coverEnd - t).toInt()
            gazeSkip.text = "Skip  ▶   (" + clock(left) + ")"
        }
    }

    /** The box: what is said in this covered part (MuteHaram's own subtitles; the website's if not ready). The
     *  newest line is large and bright, the two before it smaller and dimmer above it. */
    private fun showSaid() {
        val t = (player?.currentPosition ?: 0L) / 1000.0
        val coverStart = coverStartS
        val mine = ArrayList<String>()
        val st = madeStart
        val tx = madeText
        for (k in st.indices) if (st[k] >= coverStart - 1 && st[k] <= t + 0.3 && k < tx.size) mine.add(tx[k])
        shownMade = mine.size
        val lines = (if (mine.isNotEmpty()) mine else said).takeLast(3)
        if (lines.isEmpty()) {
            gazeSaid.text = "(nothing said yet)"
            gazeSaid.setTextColor(MUTED)
            return
        }
        gazeSaid.setTextColor(CREAM)
        val b = SpannableStringBuilder()
        for ((i, line) in lines.withIndex()) {
            if (i > 0) {
                // the gap between lines (as in the mock-up: about half a line)
                val g = b.length
                b.append("\n\u200A\n")
                b.setSpan(RelativeSizeSpan(0.36f), g, b.length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
            }
            val start = b.length
            b.append(line)
            if (i < lines.size - 1) {
                b.setSpan(ForegroundColorSpan(0x80F2ECE2.toInt()), start, b.length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
            } else {
                b.setSpan(RelativeSizeSpan(1.33f), start, b.length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
                b.setSpan(android.text.style.TypefaceSpan("sans-serif-medium"), start, b.length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
            }
        }
        gazeSaid.text = b
    }

    private fun clock(sec: Int): String = (sec / 60).toString() + ":" + String.format("%02d", sec % 60)

    /** The PC's scene check, sent with every check-in. */
    private fun readScenes(j: org.json.JSONObject) {
        val sc = j.optJSONObject("scenes")
        if (sc == null) {
            hasScenes = false
            return
        }
        val arr = sc.optJSONArray("covers")
        val out = DoubleArray((arr?.length() ?: 0) * 2)
        if (arr != null) for (k in 0 until arr.length()) {
            val r = arr.optJSONArray(k) ?: continue
            out[2 * k] = r.optDouble(0)
            out[2 * k + 1] = r.optDouble(1)
        }
        covers = out
        scenesNeed = sc.optDouble("need", 45.0).let { if (it.isNaN()) 45.0 else it }
        scenesRate = sc.optDouble("rate", 0.0).let { if (it.isNaN()) 0.0 else it }
        val sd = sc.optJSONArray("said")
        if (sd != null && sd.length() > 0 && j.optJSONObject("made") == null) {     // a film cleaned before this version
            val st = DoubleArray(sd.length())
            val tx = ArrayList<String>()
            for (k in 0 until sd.length()) {
                val r = sd.optJSONArray(k)
                st[k] = r?.optDouble(0) ?: 0.0
                tx.add(r?.optString(2) ?: "")
            }
            madeText = tx
            madeStart = st
            madeEnd = DoubleArray(st.size) { st[it] + 3.0 }
        }
        scannedTo = sc.optDouble("scanned_to", 0.0)
        scenesDone = sc.optBoolean("done", false) || sc.optString("error").isNotEmpty()
        if (!hasScenes) {
            hasScenes = true
            ui.post { refreshOverlay() }
        }
    }

    @Volatile
    private var homeProgress = -1                           // 0..100: the current loading step's bar; -1 = unknown

    /** The loading screen: which step of how many, how far along it is, how long it still takes, and the list. */
    private fun loadingText(j: org.json.JSONObject): String {
        val step = j.optInt("step", 0)
        val steps = j.optInt("steps", 0)
        val names = j.optJSONArray("step_names")
        val status = j.optString("status")
        val elapsed = j.optInt("elapsed_s", 0)
        val prog = j.optDouble("progress", Double.NaN)
        val eta = j.optInt("eta_s", -1)
        homeProgress = if (prog.isNaN()) -1 else (prog * 100).toInt().coerceIn(0, 100)
        val sb = StringBuilder()
        sb.append(status.ifEmpty { "Getting the film ready" }).append("\n")
        if (step > 0 && steps > 0) sb.append("Step ").append(step).append(" of ").append(steps).append("   ·   ")
        if (!prog.isNaN()) sb.append((prog * 100).toInt()).append(" %   ·   ")
        if (eta > 0) sb.append("about ").append(clock(eta)).append(" left   ·   ")
        sb.append(clock(elapsed)).append(" so far")
        if (names != null && step > 0) {
            sb.append("\n")
            for (k in 0 until names.length()) {
                sb.append("\n").append(if (k + 1 < step) "✓  " else if (k + 1 == step) "●  " else "○  ").append(names.optString(k))
            }
        }
        return sb.toString()
    }

    /** What the home screen card says: the first line as its title, the rest as the explanation. */
    private fun showOnHome(text: String, tappable: Boolean) {
        val lines = text.trim().split("\n", limit = 2)
        homeTitle.text = lines[0]
        homeDetail.text = if (lines.size > 1) lines[1] else ""
        homeDetail.visibility = if (lines.size > 1) View.VISIBLE else View.GONE
        val problem = Regex("(problem|could not|failed|stopped|error)", RegexOption.IGNORE_CASE).containsMatchIn(lines[0])
        val busy = !problem && !tappable &&
            Regex("(connecting|preparing|loading|starting|trying|cleaning|waiting|opening|checking|finding|step)", RegexOption.IGNORE_CASE)
                .containsMatchIn(text)
        homeBar.visibility = if (busy) View.VISIBLE else View.GONE
        val hp = homeProgress
        homeBar.isIndeterminate = hp < 0
        if (hp >= 0) {
            homeBar.max = 100
            homeBar.progress = hp
            homeBar.progressTintList = ColorStateList.valueOf(TEAL)
        }
        (homeDot.background as GradientDrawable).setColor(if (problem) WARN else TEAL)
        homeCard.background = pill(0xB3081A2B.toInt(), if (tappable) TEAL else TEAL_DIM, 18)
        val addr = prefs.getString("addr", "") ?: ""
        homeFooter.text = if (addr.isBlank()) "Not connected yet: tap Settings" else "PC  $addr"
    }
    private val prefs by lazy { getSharedPreferences("mh", MODE_PRIVATE) }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        val root = FrameLayout(this)
        root.setBackgroundColor(Color.BLACK)
        playerView = PlayerView(this).apply {
            setShowSubtitleButton(false)          // the "Subtitles" button below chooses: the website's / MuteHaram's / off
            controllerShowTimeoutMs = 3500
        }
        playerView.subtitleView?.apply {
            // film-style: white, slightly bold, a thin black outline, near the bottom; websites' own styling is ignored
            setStyle(CaptionStyleCompat(Color.WHITE, Color.TRANSPARENT, Color.TRANSPARENT,
                CaptionStyleCompat.EDGE_TYPE_OUTLINE, Color.BLACK, Typeface.create("sans-serif-medium", Typeface.NORMAL)))
            setApplyEmbeddedStyles(false)
            setApplyEmbeddedFontSizes(false)
            setFractionalTextSize(0.058f)
            setBottomPaddingFraction(0.07f)
        }
        root.addView(
            playerView,
            ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
        )

        // the home screen (nothing playing yet): logo, name and a card saying what is happening
        home = buildHome()
        root.addView(home, ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))

        // the cover, as in the approved mock-up: every size and gap is a share of the screen's width (u = 1 %),
        // set once the screen size is known (see the layout listener below)
        val coverLogo = ImageView(this).apply { setImageResource(R.drawable.mh_logo) }
        val coverArabic = TextView(this).apply {
            text = "غضّ البصر"
            setTextColor(TEAL)
            gravity = Gravity.CENTER
            includeFontPadding = false
        }
        gazeTitle = TextView(this).apply {
            setTextColor(CREAM)
            typeface = Typeface.create(Typeface.SERIF, Typeface.BOLD)
            gravity = Gravity.CENTER
            includeFontPadding = false
        }
        gazeLine = TextView(this).apply {
            setTextColor(MUTED)
            gravity = Gravity.CENTER
            includeFontPadding = false
        }
        gazeProgress = TextView(this).apply {
            setTextColor(TEAL)
            gravity = Gravity.CENTER
            visibility = View.GONE
        }
        val coverLabel = TextView(this).apply {
            text = "WHAT IS SAID"
            setTextColor(TEAL)
            letterSpacing = 0.14f
            typeface = Typeface.DEFAULT_BOLD
            gravity = Gravity.CENTER
            includeFontPadding = false
        }
        gazeSaid = TextView(this).apply {
            setTextColor(CREAM)
            setLineSpacing(0f, 1.32f)
            gravity = Gravity.CENTER
            includeFontPadding = false
        }
        gazeSaidBox = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            visibility = View.GONE
            addView(coverLabel, LinearLayout.LayoutParams(-1, -2))
            addView(gazeSaid, LinearLayout.LayoutParams(-1, -2))
        }
        val coverCol = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            addView(coverLogo, LinearLayout.LayoutParams(dp(52), dp(52)))
            addView(coverArabic, LinearLayout.LayoutParams(-2, -2))
            addView(gazeTitle, LinearLayout.LayoutParams(-2, -2))
            addView(gazeLine, LinearLayout.LayoutParams(-2, -2))
            addView(gazeProgress, LinearLayout.LayoutParams(-2, -2))
            addView(gazeSaidBox, LinearLayout.LayoutParams(-1, -2))
        }
        gazeSkip = TextView(this).apply {
            setTextColor(CREAM)
            typeface = Typeface.DEFAULT_BOLD
            gravity = Gravity.CENTER
            includeFontPadding = false
            visibility = View.GONE
            setOnClickListener { player?.seekTo(((coverEnd + 0.2) * 1000).toLong()) }
        }
        gazeCover = FrameLayout(this).apply {
            background = GradientDrawable(GradientDrawable.Orientation.TL_BR, intArrayOf(NAVY_DEEP, NAVY, TEAL_DEEP))
            visibility = View.GONE
            isClickable = false
            addView(coverCol, FrameLayout.LayoutParams(-1, -2, Gravity.TOP))
            addView(gazeSkip, FrameLayout.LayoutParams(-2, -2, Gravity.BOTTOM or Gravity.CENTER_HORIZONTAL))
        }
        gazeCover.addOnLayoutChangeListener { _, l, t, r, b, ol, ot, or_, ob ->
            if (r - l == or_ - ol && b - t == ob - ot) return@addOnLayoutChangeListener
            val u = minOf((r - l).toFloat(), (b - t) * 1.6f) / 100f        // 1 % of the width (16:10 or wider)
            val px = android.util.TypedValue.COMPLEX_UNIT_PX
            fun lp(v: View) = v.layoutParams as LinearLayout.LayoutParams
            val logo = (5.2f * u).toInt()
            lp(coverLogo).width = logo; lp(coverLogo).height = logo
            coverArabic.setTextSize(px, 2.6f * u); lp(coverArabic).topMargin = (0.8f * u).toInt()
            gazeTitle.setTextSize(px, 3.4f * u)
            gazeLine.setTextSize(px, 1.45f * u); lp(gazeLine).topMargin = (0.5f * u).toInt()
            gazeProgress.setTextSize(px, 1.9f * u); lp(gazeProgress).topMargin = (1.4f * u).toInt()
            coverLabel.setTextSize(px, 1.25f * u)
            gazeSaid.setTextSize(px, 2.15f * u)
            lp(gazeSaid).topMargin = (1.1f * u).toInt()
            val box = lp(gazeSaidBox)
            box.topMargin = (2.6f * u).toInt()
            box.width = (80f * u).toInt()
            box.gravity = Gravity.CENTER_HORIZONTAL
            gazeSaidBox.setPadding((2.6f * u).toInt(), (1.8f * u).toInt(), (2.6f * u).toInt(), (2.2f * u).toInt())
            gazeSaidBox.background = GradientDrawable().apply {
                setColor(0x9E040E19.toInt()); cornerRadius = 1.6f * u; setStroke(dp(1), 0x664FA89A)
            }
            coverCol.setPadding(0, (4.5f * u).toInt(), 0, 0)
            gazeSkip.setTextSize(px, 1.75f * u)
            gazeSkip.setPadding((2.4f * u).toInt(), (1f * u).toInt(), (2.4f * u).toInt(), (1f * u).toInt())
            gazeSkip.background = GradientDrawable().apply {
                setColor(0xD915524F.toInt()); cornerRadius = 50f * u; setStroke(dp(1), TEAL)
            }
            (gazeSkip.layoutParams as FrameLayout.LayoutParams).bottomMargin = (4f * u).toInt()
            gazeCover.post { gazeCover.requestLayout() }
        }
        root.addView(gazeCover, ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))

        // messages while a film plays: a rounded panel at the top, out of the way of the play/pause button
        status = TextView(this).apply {
            setTextColor(CREAM)
            background = pill(0xE6081A2B.toInt(), TEAL_DIM)
            textSize = 15f
            setPadding(dp(20), dp(12), dp(20), dp(12))
            gravity = Gravity.CENTER
            visibility = View.GONE
            isClickable = false             // a plain message never catches a tap meant for the player (pause ...)
            isFocusable = false
        }
        root.addView(
            status,
            FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.TOP or Gravity.CENTER_HORIZONTAL
            ).apply { topMargin = dp(20) }
        )

        val gear = TextView(this).also { gearButton = it }.apply {
            text = "⚙  Settings"
            setTextColor(CREAM)
            background = pill(0xCC081A2B.toInt(), TEAL_DIM)
            textSize = 14f
            setPadding(dp(16), dp(9), dp(16), dp(9))
            setOnClickListener { togglePanel() }
        }
        buildPanel(root)
        root.addView(
            gear,
            FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.TOP or Gravity.END
            ).apply { setMargins(dp(16), dp(16), dp(16), dp(16)) }
        )
        modeButton = TextView(this).apply {
            setTextColor(CREAM)
            background = pill(0xCC081A2B.toInt(), TEAL_DIM)
            textSize = 14f
            setPadding(dp(16), dp(9), dp(16), dp(9))
            visibility = View.GONE
        }
        root.addView(
            modeButton,
            FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.TOP or Gravity.START
            ).apply { setMargins(dp(16), dp(16), dp(16), dp(16)) }
        )
        gazeButton = TextView(this).apply {
            setTextColor(CREAM)
            textSize = 14f
            setPadding(dp(16), dp(9), dp(16), dp(9))
            visibility = View.GONE
            setOnClickListener {
                prefs.edit().putBoolean("gaze", !gazeOn()).apply()
                showGazeButton()
                checkGaze()
            }
        }
        root.addView(
            gazeButton,
            FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.TOP or Gravity.START
            ).apply { setMargins(dp(16), dp(68), dp(16), dp(16)) }
        )
        showGazeButton()
        ui.post(gazeTimer)
        levelButton = TextView(this).apply {
            setTextColor(CREAM)
            textSize = 14f
            setPadding(dp(16), dp(9), dp(16), dp(9))
            background = pill(0xCC081A2B.toInt(), TEAL_DIM)
            visibility = View.GONE
            setOnClickListener { changeLevel() }
        }
        root.addView(
            levelButton,
            FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.TOP or Gravity.START
            ).apply { setMargins(dp(16), dp(120), dp(16), dp(16)) }
        )
        subsButton = TextView(this).apply {
            setTextColor(CREAM)
            textSize = 14f
            setPadding(dp(16), dp(9), dp(16), dp(9))
            visibility = View.GONE
            setOnClickListener { chooseSubs() }
        }
        root.addView(
            subsButton,
            FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.TOP or Gravity.START
            ).apply { setMargins(dp(16), dp(172), dp(16), dp(16)) }
        )
        // "Music here": music slipped through just now. The PC notes this moment (numbers only, no sound kept)
        musicHereButton = TextView(this).apply {
            text = "♪  Music here"
            setTextColor(CREAM)
            textSize = 14f
            setPadding(dp(16), dp(9), dp(16), dp(9))
            background = pill(0xCC081A2B.toInt(), TEAL_DIM)
            visibility = View.GONE
            setOnClickListener { reportMusic() }
        }
        root.addView(
            musicHereButton,
            FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.TOP or Gravity.START
            ).apply { setMargins(dp(16), dp(224), dp(16), dp(16)) }
        )
        setContentView(root)
        // Settings and the sound-mode button appear together with the player's controls (tap the picture) and fade with them.
        playerView.setControllerVisibilityListener(PlayerView.ControllerVisibilityListener { v ->
            controlsVisible = v == View.VISIBLE
            refreshOverlay()
        })

        WindowCompat.setDecorFitsSystemWindows(window, false)
        WindowInsetsControllerCompat(window, root).apply {
            hide(WindowInsetsCompat.Type.systemBars())
            systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        }

        if (prefs.getString("addr", "").isNullOrBlank()) ui.post { openPanel(editPc = true) }
        // closing the app (or the system closing it while the screen was off) must not lose the place in the film
        resumeId = prefs.getLong("resumeId", -1L)
        resumeMs = prefs.getLong("resumeMs", 0L)
        // if the app ever crashes, say why the next time it opens (so it can be reported and fixed)
        prefs.getString("lastCrash", null)?.let {
            prefs.edit().remove("lastCrash").apply()
            AlertDialog.Builder(this, android.R.style.Theme_DeviceDefault_Dialog_Alert).setTitle("The player stopped unexpectedly last time")
                .setMessage("Please send this to whoever set up MuteHaram:\n\n" + it.take(1500))
                .setPositiveButton("OK", null).show()
        }
        val previous = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { t, e ->
            try {
                prefs.edit().putString("lastCrash", android.util.Log.getStackTraceString(e)).commit()
            } catch (_: Throwable) {
            }
            previous?.uncaughtException(t, e)
        }
    }

    private var poller: Thread? = null

    override fun onStart() {
        super.onStart()
        running = true
        ui.removeCallbacks(remember)
        ui.post(remember)
        if (poller?.isAlive != true) {          // coming back quickly: the earlier loop is still running
            poller = Thread { pollLoop() }.apply { isDaemon = true; start() }
        }
    }

    override fun onStop() {
        super.onStop()
        running = false
        player?.pause()
    }

    override fun onDestroy() {
        super.onDestroy()
        running = false
        player?.release()
        player = null
    }

    // ------------------------------------------------------------------ settings

    // ------------------------------------------------------------------ settings panel
    // Drops down from under the Settings button (top right); Settings again or a tap on the film folds it away.
    // PC: connected / not connected (address and token boxes). App: check for updates and update in the app.

    private lateinit var panel: LinearLayout
    private lateinit var panelScrim: View
    private var panelOpen = false
    private var editPcOpen = false
    private var updState = "idle"            // idle | checking | latest | available | downloading | installing | error
    private var updText = ""
    private var updBuild = -1
    private var updUrl: String? = null
    private var updPercent = 0

    private fun buildPanel(root: FrameLayout) {
        panelScrim = View(this).apply {
            visibility = View.GONE
            setOnClickListener { closePanel() }
        }
        root.addView(panelScrim, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        panel = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(18), dp(72), dp(18), dp(18))
            background = GradientDrawable(GradientDrawable.Orientation.TL_BR, intArrayOf(NAVY_DEEP, NAVY, TEAL_DEEP)).apply {
                cornerRadii = floatArrayOf(0f, 0f, 0f, 0f, 0f, 0f, dp(18).toFloat(), dp(18).toFloat())
                setStroke(dp(1), TEAL_DIM)
            }
            elevation = dp(12).toFloat()
            visibility = View.GONE
            isClickable = true                // taps inside the panel do not reach the film
        }
        val scroll = android.widget.ScrollView(this).apply { addView(panel) }
        val width = minOf(dp(400), (resources.displayMetrics.widthPixels * 0.45).toInt())
        root.addView(scroll, FrameLayout.LayoutParams(width, ViewGroup.LayoutParams.WRAP_CONTENT, Gravity.TOP or Gravity.END))
    }

    private fun togglePanel() = if (panelOpen) closePanel() else openPanel()

    private fun openPanel(editPc: Boolean = false) {
        editPcOpen = editPc || (prefs.getString("addr", "") ?: "").isBlank()
        panelOpen = true
        renderPanel()
        panel.visibility = View.VISIBLE
        panelScrim.visibility = View.VISIBLE
        panel.post {
            panel.translationY = -panel.height.toFloat()
            panel.animate().translationY(0f).setDuration(220).start()
        }
        refreshOverlay()
        ui.removeCallbacks(panelTick)
        ui.postDelayed(panelTick, 1500)
    }

    private fun closePanel() {
        if (!panelOpen) return
        panelOpen = false
        panelScrim.visibility = View.GONE
        panel.animate().translationY(-panel.height.toFloat()).setDuration(200).withEndAction {
            if (!panelOpen) panel.visibility = View.GONE
        }.start()
        ui.removeCallbacks(panelTick)
        hideKeyboard()
        refreshOverlay()
    }

    /** Keeps "Connected to the PC" current while the panel is open (not while typing in the boxes). */
    private val panelTick: Runnable = object : Runnable {
        override fun run() {
            if (!panelOpen) return
            if (!editPcOpen) renderPanel()
            ui.postDelayed(this, 1500)
        }
    }

    private fun hideKeyboard() {
        val imm = getSystemService(INPUT_METHOD_SERVICE) as android.view.inputmethod.InputMethodManager
        imm.hideSoftInputFromWindow(panel.windowToken, 0)
    }

    private fun section(title: String) = TextView(this).apply {
        text = title.uppercase()
        setTextColor(TEAL)
        textSize = 12f
        letterSpacing = 0.14f
        setPadding(dp(2), dp(4), 0, dp(6))
    }

    private fun card() = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(dp(14), dp(12), dp(14), dp(14))
        background = pill(0x73040E19, TEAL_DIM, 12)
    }

    private fun line(text: String, dot: Int? = null, bold: Boolean = false, small: Boolean = false) = TextView(this).apply {
        this.text = if (dot != null) "●  $text" else text
        setTextColor(if (small) 0xFFA9B8C2.toInt() else CREAM)
        textSize = if (small) 13f else 15f
        if (bold) setTypeface(typeface, Typeface.BOLD)
        if (dot != null) {
            val sp = SpannableStringBuilder(this.text)
            sp.setSpan(ForegroundColorSpan(dot), 0, 1, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
            this.text = sp
        }
        setPadding(0, dp(2), 0, dp(2))
    }

    private fun button(text: String, quiet: Boolean = false, onTap: () -> Unit) = TextView(this).apply {
        this.text = text
        setTextColor(CREAM)
        textSize = 14f
        gravity = Gravity.CENTER
        setPadding(dp(14), dp(10), dp(14), dp(10))
        background = pill(if (quiet) 0x00000000 else 0xD915524F.toInt(), TEAL)
        setOnClickListener { onTap() }
    }

    private fun gap(v: View, topDp: Int): View {
        v.layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
            .apply { topMargin = dp(topDp) }
        return v
    }

    private fun renderPanel() {
        panel.removeAllViews()
        val addr = (prefs.getString("addr", "") ?: "").trim()
        val connected = addr.isNotEmpty() && System.currentTimeMillis() - lastPollOkAt < 8000

        // ---- PC
        panel.addView(section("PC"))
        val pc = card()
        if (editPcOpen) {
            pc.addView(line(if (connected) "Connected to the PC" else "Not connected to the PC",
                dot = if (connected) TEAL else 0xFF8A96A0.toInt(), bold = true))
            val a = EditText(this).apply {
                hint = "PC address, e.g. 192.168.137.1"
                setText(addr)
                setTextColor(CREAM)
                setHintTextColor(0xFF7F8C96.toInt())
                inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            }
            val t = EditText(this).apply {
                hint = "Token (bottom of the library window on the PC)"
                setText(prefs.getString("tok", ""))
                setTextColor(CREAM)
                setHintTextColor(0xFF7F8C96.toInt())
            }
            pc.addView(gap(a, 6))
            pc.addView(t)
            pc.addView(gap(button("Connect to PC") {
                prefs.edit().putString("addr", a.text.toString().trim()).putString("tok", t.text.toString().trim()).apply()
                currentId = -1L
                lastPollOkAt = 0L
                editPcOpen = false
                hideKeyboard()
                renderPanel()
            }, 10))
        } else if (connected) {
            pc.addView(line("Connected to the PC", dot = TEAL, bold = true))
            pc.addView(line(addr, small = true))
            pc.addView(gap(button("Change PC", quiet = true) { editPcOpen = true; renderPanel() }, 8))
        } else {
            pc.addView(line("Not connected to the PC", dot = 0xFF8A96A0.toInt(), bold = true))
            pc.addView(line("Saved PC: $addr. It answers once a film is sent from the PC (or check that the PC is on this Wi-Fi).", small = true))
            pc.addView(gap(button("Change PC", quiet = true) { editPcOpen = true; renderPanel() }, 8))
        }
        panel.addView(pc)

        // ---- App
        panel.addView(gap(section("App"), 14))
        val app = card()
        app.addView(line("MuteHaram build " + Updater.thisBuild(), small = true))
        when (updState) {
            "available" -> app.addView(gap(button("Update to build $updBuild") { startUpdate() }, 8))
            "checking", "downloading", "installing" -> {}
            else -> app.addView(gap(button("Check for updates") { checkUpdates() }, 8))
        }
        if (updText.isNotEmpty()) {
            app.addView(gap(line(updText, dot = if (updState == "latest") TEAL else null, small = updState != "latest"), 8))
        }
        if (updState == "downloading") {
            val bar = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
                max = 100
                progress = updPercent
                progressTintList = ColorStateList.valueOf(TEAL)
            }
            app.addView(gap(bar, 6))
        }
        panel.addView(app)
    }

    private fun checkUpdates() {
        updState = "checking"; updText = "Looking for a newer version ..."
        renderPanel()
        Updater.check { build, url, err ->
            ui.post {
                when {
                    err != null -> { updState = "error"; updText = "Could not check: $err" }
                    url == null || build <= Updater.thisBuild() -> { updState = "latest"; updText = "You have the latest update" }
                    else -> { updState = "available"; updBuild = build; updUrl = url; updText = "" }
                }
                if (panelOpen) renderPanel()
            }
        }
    }

    private fun startUpdate() {
        val url = updUrl ?: return
        if (!Updater.mayInstall(this)) {
            updState = "available"
            updText = "First allow MuteHaram to install updates (the switch on the screen that opened), then come back and tap Update."
            renderPanel()
            Updater.askToAllow(this)
            return
        }
        updState = "downloading"; updPercent = 0; updText = "Downloading build $updBuild ..."
        renderPanel()
        Updater.install(this, url,
            progress = { pct -> ui.post { updPercent = pct; if (panelOpen && updState == "downloading") renderPanel() } },
            done = { err ->
                ui.post {
                    if (err != null) { updState = "error"; updText = "Could not update: $err" }
                    else { updState = "installing"; updText = "Installing build $updBuild ... the app closes for a moment. If it does not open again by itself, tap the MuteHaram icon." }
                    if (panelOpen) renderPanel()
                }
            })
    }

    // ------------------------------------------------------------------ talking to the PC

    /** A message. While the film plays it sits at the top, out of the way of the play/pause button.
     *  Only messages that say "tap here" react to a tap (retry, or play the old session that is waiting). */
    private fun setStatus(text: String?, tappable: Boolean = false) {
        ui.post {
            if (text == null) {
                status.visibility = View.GONE
                status.setOnClickListener(null)
                status.isClickable = false
            } else {
                // nothing playing: the home screen's card says it; while a film plays: the panel at the top
                showOnHome(text, tappable)
                status.text = text
                status.visibility = if (player != null) View.VISIBLE else View.GONE
                val target = if (player != null) status else homeCard
                if (tappable) {
                    target.setOnClickListener {
                        pendingOld?.let { o -> acceptedOldId = o.id; pendingOld = null }
                        stoppedId = -1L
                        autoRetries = 0
                        currentId = -1L
                        setStatus("Trying again ...")
                    }
                } else {
                    status.setOnClickListener(null)
                    status.isClickable = false
                    homeCard.setOnClickListener(null)
                    homeCard.isClickable = false
                }
            }
        }
    }

    private fun httpGet(url: String, readTimeoutMs: Int = 4000): String {
        val c = URL(url).openConnection() as HttpURLConnection
        c.connectTimeout = 3000
        c.readTimeout = readTimeoutMs
        try {
            when (c.responseCode) {
                200 -> return c.inputStream.bufferedReader().readText()
                401 -> throw IOException("the token is wrong (tap Settings)")
                else -> throw IOException("the PC answered " + c.responseCode)
            }
        } finally {
            c.disconnect()
        }
    }

    private fun pollLoop() {
        while (running) {
            val host = (prefs.getString("addr", "") ?: "").trim().substringBefore(':')
            val tok = (prefs.getString("tok", "") ?: "").trim()
            if (host.isEmpty()) {
                if (player == null) setStatus("Tap Settings and type the PC's address and token")
            } else {
                try {
                    val url = "http://" + host + ":47804/session.json?t=" + URLEncoder.encode(tok, "UTF-8") +
                        (if (diag.isEmpty()) "" else "&diag=" + URLEncoder.encode(diag, "UTF-8")) +
                        (if (resumeId == currentId && resumeMs > 0) "&pos=" + resumeMs else "") +
                        (if (madeFor == currentId) "&subs_from=" + madeText.size else "&subs_from=0")
                    val text = httpGet(url)
                    pollFailures = 0
                    lastPollOkAt = System.currentTimeMillis()
                    if (waitingShown) { waitingShown = false; if (player != null) setStatus(null) }
                    val j = org.json.JSONObject(text)
                    if (j.optBoolean("preparing")) {
                        // "Send to the tablet" was pressed: the PC opens the film and cleans its first seconds
                        if (player == null || !playingNow) {
                            if (j.optBoolean("failed")) {
                                homeProgress = -1
                                setStatus(j.optString("status") + "\n(details in the window on the PC)")
                            } else setStatus(loadingText(j))
                        }
                        Thread.sleep(1000)
                        continue
                    }
                    homeProgress = -1
                    val s = SessionInfo.parse(text)
                    readScenes(j)
                    readMade(j, s.id)
                    val lv = j.optString("level")
                    if (lv != pcLevel && !levelBusy) {
                        pcLevel = lv
                        ui.post { refreshOverlay() }
                    }
                    if (s.id == stoppedId) {
                        // this film failed to play: leave the error message up until it is tapped or a new film is sent
                    } else if (s.id == resumeId && resumeMs > 0 && s.id != currentId) {
                        // the same film again after a problem: carry on where it was, never from the beginning
                        pendingOld = null
                        currentId = s.id
                        val pos = resumeMs / 1000.0
                        ui.post { play(s.copy(startSeconds = pos), host, tok) }
                    } else if (s.id != currentId) {
                        if (s.ageSeconds > 180 && s.id != acceptedOldId) {
                            pendingOld = s
                            if (player == null) {
                                setStatus(
                                    "The PC still has a session from " + (s.ageSeconds / 60) + " minutes ago." + "\n" +
                                        "For a fresh one: on the PC use the MuteHaram icon's menu, Send to the tablet." + "\n" +
                                        "Or tap here to play the old one anyway.", tappable = true
                                )
                            }
                        } else {
                            pendingOld = null
                            currentId = s.id
                            ui.post { play(s, host, tok) }
                        }
                    } else if (player == null) {
                        setStatus("Connected to the PC")
                    }
                } catch (e: Exception) {
                    pollFailures++
                    if (player != null && pollFailures >= 3 &&
                        (e is java.net.ConnectException || e is java.net.SocketTimeoutException)) {
                        // the PC stopped sending (cancelled there, or switched off): stop here too, and say so
                        ui.post {
                            player?.release()
                            player = null
                            playerView.player = null
                            current = null
                            refreshOverlay()
                        }
                        stoppedId = -1L
                        currentId = -1L
                        setStatus("The PC stopped sending the film.\nSend it again from the PC when you want to carry on (it continues where it was).")
                    } else if (stoppedId == -1L && (player == null || !playingNow)) {
                        val why = when (e) {
                            is java.net.ConnectException, is java.net.SocketTimeoutException ->
                                "Nothing has been sent from the PC yet (or the PC is not on this Wi-Fi)."
                            else -> e.message ?: e.javaClass.simpleName
                        }
                        waitingShown = player != null
                        setStatus(
                            "Waiting for the PC (" + host + ")\n" +
                                "On the PC: open the video, then use the MuteHaram icon's menu: Send to the tablet.\n" + why
                        )
                    }
                }
            }
            try {
                Thread.sleep(2000)
            } catch (_: InterruptedException) {
            }
        }
    }

    // ------------------------------------------------------------------ playing

    private fun showMode(mode: String) {
        modeButton.text = when (mode) {
            "precleaned" -> "Sound: cleaned in advance on the PC (library)"
            else -> "Sound: music removed by the PC"
        }
        refreshOverlay()
    }

    /** The two buttons are visible with the controls, or whenever nothing is playing yet. */
    private fun refreshOverlay() {
        home.visibility = if (player == null) View.VISIBLE else View.GONE
        val show = controlsVisible || player == null
        gearButton.visibility = if (show || panelOpen) View.VISIBLE else View.GONE
        modeButton.visibility = if (show && current != null) View.VISIBLE else View.GONE
        gazeButton.visibility = if (show && current != null && hasScenes) View.VISIBLE else View.GONE
        val live = pcLevel in LEVEL_NAMES
        levelButton.visibility = if (show && current != null && live) View.VISIBLE else View.GONE
        if (live) levelButton.text = "♪  Music removal: " + LEVEL_NAMES[pcLevel]
        subsButton.visibility = if (show && current != null) View.VISIBLE else View.GONE
        musicHereButton.visibility = if (show && current != null) View.VISIBLE else View.GONE
        subsButton.text = "CC  Subtitles: " + SUBS_NAMES[subsMode()] +
            if (shownSubs() != subsMode()) " (none on the site: MuteHaram's)" else ""
        subsButton.background = pill(if (subsMode() == "off") 0xCC081A2B.toInt() else 0xCC15524F.toInt(),
            if (subsMode() == "off") TEAL_DIM else TEAL)
        stackLeftButtons()
    }

    /** The buttons on the left sit one under the other with no gap where a hidden one would be. */
    private fun stackLeftButtons() {
        var top = dp(16)
        for (b in listOf(modeButton, gazeButton, levelButton, subsButton, musicHereButton)) {
            if (b.visibility != View.VISIBLE) continue
            val lp = b.layoutParams as FrameLayout.LayoutParams
            if (lp.topMargin != top) { lp.topMargin = top; b.layoutParams = lp }
            top += dp(52)
        }
    }

    /** True when the film site refused a piece (403/410; the PC passes the site's refusal on as 410): its signed links have run out. */
    private fun siteLinkExpired(error: Throwable): Boolean {
        var c: Throwable? = error
        var depth = 0
        while (c != null && depth < 8) {
            if (c is HttpDataSource.InvalidResponseCodeException &&
                (c.responseCode == 410 || (c.responseCode == 403 && c.dataSpec.uri.port != 47804))) return true
            c = c.cause
            depth++
        }
        return false
    }

    private fun noteLoad(info: LoadEventInfo, error: IOException?) {
        val which = if (info.uri.port == 47804) "PC sound" else "picture"
        val a = loads.getOrPut(which) { LongArray(4) }
        if (error == null) {
            a[0]++; a[1] += info.bytesLoaded; a[2] += info.loadDurationMs
        } else {
            a[3]++
            var why = (error.message ?: error.javaClass.simpleName).take(120)
            var c: Throwable? = error.cause
            var depth = 0
            while (c != null && depth < 3) {
                why += " <- " + c.javaClass.simpleName + ": " + (c.message ?: "").take(100) +
                    " @" + c.stackTrace.take(4).joinToString(" < ") { it.className.substringAfterLast('.') + "." + it.methodName + ":" + it.lineNumber }
                c = c.cause; depth++
            }
            lastLoadError = which + " (" + info.uri.lastPathSegment?.take(30) + "): " + why
        }
        updateDiag()
    }

    private fun updateDiag() {
        val parts = ArrayList<String>()
        parts.add("stalls " + stalls + (if (stallInfo.isEmpty()) "" else " (" + stallInfo + ")"))
        for ((k, a) in loads) {
            val mbit = if (a[2] > 0) a[1] * 8.0 / a[2] / 1000.0 else 0.0
            parts.add(k + ": " + a[0] + " pieces at " + String.format("%.1f", mbit) + " Mbit/s, " + a[3] + " failed")
        }
        if (lastLoadError.isNotEmpty()) parts.add("last failure " + lastLoadError)
        diag = parts.joinToString(" | ")
    }

    private fun play(s: SessionInfo, host: String, token: String, withSubs: Boolean = true) {
        current = s
        curHost = host
        curToken = token
        showMode(s.mode)
        setStatus(("Starting " + s.title).trim())
        player?.release()
        playingNow = false
        loads.clear(); lastLoadError = ""; stalls = 0; stallInfo = ""; diag = ""

        val http = DefaultHttpDataSource.Factory()
            .setAllowCrossProtocolRedirects(true)
            .setConnectTimeoutMs(15000)
            .setReadTimeoutMs(30000)
        if (s.headers.isNotEmpty()) http.setDefaultRequestProperties(s.headers)
        s.headers.entries.firstOrNull { it.key.equals("user-agent", ignoreCase = true) }
            ?.let { http.setUserAgent(it.value) }
        val dataFactory = DefaultDataSource.Factory(this, http)

        // Captions go through the player library's own loader (the only way it can read them). If anything
        // fails while captions are on, onPlayerError below plays again WITHOUT them.
        val subs = if (withSubs) s.subs.mapIndexed { i, pair ->
            MediaItem.SubtitleConfiguration.Builder(Uri.parse(pair.first))
                .setMimeType(SessionInfo.subtitleMime(pair.first))
                .setLanguage(if (pair.second.isEmpty()) null else pair.second)
                .setSelectionFlags(if (i == 0) C.SELECTION_FLAG_DEFAULT else 0)
                .build()
        } else emptyList()
        // "/pic/..." = the picture passes through the PC (it adds the decoding header the site leaves out mid-film)
        val videoUrl = if (s.video.startsWith("/"))
            "http://" + host + ":47804" + s.video + "?t=" + URLEncoder.encode(token, "UTF-8") else s.video
        val itemBuilder = MediaItem.Builder().setUri(videoUrl).setSubtitleConfigurations(subs)
        if (s.kind == "hls") itemBuilder.setMimeType(MimeTypes.APPLICATION_M3U8)
        if (s.kind == "dash") itemBuilder.setMimeType(MimeTypes.APPLICATION_MPD)
        // captions are read the older, whole-file way: the newer way (reading them along with the picture) failed
        // with "IllegalStateException" when a film was carried on from the middle (2026-12-18)
        val video = DefaultMediaSourceFactory(dataFactory)
            .experimentalParseSubtitlesDuringExtraction(false)
            .createMediaSource(itemBuilder.build())

        val audioUrl = "http://" + host + ":47804" + s.audio + "?t=" + URLEncoder.encode(token, "UTF-8")
        // the PC may need ~15 s to open the film after a switch or a skip: wait for it instead of giving up
        val audio = ProgressiveMediaSource.Factory(
            DefaultHttpDataSource.Factory().setConnectTimeoutMs(15000).setReadTimeoutMs(90000)
        )
            .createMediaSource(MediaItem.fromUri(audioUrl))

        // keep ~5 minutes of film ready: website servers and home internet slow down now and then, and a
        // small reserve turns every dip into a freeze. After a stall, wait for 10 s of film so it does not stutter.
        val load = DefaultLoadControl.Builder()
            .setBufferDurationsMs(120_000, 300_000, 2_500, 10_000)
            .setTargetBufferBytes(220 * 1024 * 1024)
            .setPrioritizeTimeOverSizeThresholds(true)
            .build()
        val p = ExoPlayer.Builder(this)
            .setLoadControl(load)
            .setSeekBackIncrementMs(10_000)
            .setSeekForwardIncrementMs(30_000)
            .build()
        p.addAnalyticsListener(object : AnalyticsListener {
            override fun onLoadCompleted(t: AnalyticsListener.EventTime, info: LoadEventInfo, data: MediaLoadData) {
                noteLoad(info, null)
            }

            override fun onLoadError(t: AnalyticsListener.EventTime, info: LoadEventInfo, data: MediaLoadData,
                                     error: IOException, wasCanceled: Boolean) {
                noteLoad(info, error)
            }
        })
        p.addListener(object : Player.Listener {
            override fun onPlayerError(error: PlaybackException) {
                // The film site's links stop working about an hour after its page was opened on the PC (it answers
                // 403/410). Retrying cannot help, and only a fresh page on the PC gives new links: say so plainly.
                if (siteLinkExpired(error)) {
                    val pos = maxOf(p.currentPosition, if (resumeId == s.id) resumeMs else 0L)
                    resumeId = s.id
                    resumeMs = pos
                    stoppedId = s.id
                    currentId = s.id
                    ui.post { if (player === p) p.stop() }
                    android.util.Log.w("MuteHaramPlayer", "the film site refused the tablet (links expired)", error)
                    setStatus("The film site's link has run out (they stop working about an hour after the page was opened).\n" +
                        "On the PC: reload the film's page, then use the MuteHaram icon's menu: Send to the tablet.\n" +
                        "It carries on from " + (pos / 60000) + ":" + String.format("%02d", (pos / 1000) % 60) + ".")
                    return
                }
                if (withSubs && s.subs.isNotEmpty()) {
                    android.util.Log.w("MuteHaramPlayer", "playback failed with captions; retrying without them", error)
                    ui.post { play(s, host, token, false) }
                    return
                }
                // carry on from where it was, never from the beginning: a few automatic retries, then ask
                val pos = maxOf(p.currentPosition, if (resumeId == s.id) resumeMs else 0L)
                resumeId = s.id
                resumeMs = pos
                val now = System.currentTimeMillis()
                if (now - lastRetryAt > 120_000) autoRetries = 0
                if (autoRetries < 3) {
                    autoRetries++
                    lastRetryAt = now
                    android.util.Log.w("MuteHaramPlayer", "playback problem; retry " + autoRetries + " from " + pos / 1000 + " s", error)
                    setStatus("Playback hiccup, carrying on from " + (pos / 60000) + ":" + String.format("%02d", (pos / 1000) % 60) + " ...")
                    ui.postDelayed({ if (player === p) play(s.copy(startSeconds = pos / 1000.0), host, token, withSubs) }, 2000)
                    return
                }
                // give up on this film until the message is tapped (no endless restarting, the message stays up)
                stoppedId = s.id
                currentId = s.id
                ui.post { if (player === p) p.stop() }
                var why = ""
                var c: Throwable? = error.cause
                var depth = 0
                while (c != null && depth < 4) {
                    why += "\n  caused by " + c.javaClass.simpleName + ": " + (c.message ?: "")
                    c = c.cause
                    depth++
                }
                android.util.Log.e("MuteHaramPlayer", "playback error", error)
                setStatus("Playback problem: " + error.errorCodeName + "\n" + (error.message ?: "") + why + "\n(tap here to try again)", tappable = true)
            }

            override fun onCues(cueGroup: androidx.media3.common.text.CueGroup) {
                if (!covering) return
                val text = cueGroup.cues.mapNotNull { it.text?.toString()?.trim() }.filter { it.isNotEmpty() }.joinToString(" ")
                if (text.isNotEmpty() && said.lastOrNull() != text) {
                    said.add(text)
                    showSaid()
                }
            }

            override fun onIsPlayingChanged(isPlaying: Boolean) {
                if (player === p) playingNow = isPlaying
                if (player === p && isPlaying && waitingShown) { waitingShown = false; setStatus(null) }
            }

            override fun onTracksChanged(tracks: Tracks) {
                preferPcAudio(p, tracks)
            }

            override fun onPlaybackStateChanged(state: Int) {
                if (state == Player.STATE_READY) {
                    // say which sound is playing for a few seconds, so it is obvious if the PC's audio is not used
                    val audioGroups = p.currentTracks.groups.filter { it.type == C.TRACK_TYPE_AUDIO }
                    val cleaned = audioGroups.any { g ->
                        g.isSelected && (0 until g.length).any { g.getTrackFormat(it).sampleMimeType == s.pcAudioMime }
                    }
                    setStatus(if (cleaned) "Sound: cleaned by the PC" else "Sound: ORIGINAL (the PC's cleaned sound is not playing)")
                    ui.postDelayed({ if (player === p) setStatus(null) }, 4000)
                }
                else if (state == Player.STATE_BUFFERING) {
                    setStatus("Loading ...")
                    if (p.currentPosition > 1000) {
                        stalls++
                        val pos = p.currentPosition / 1000
                        stallInfo = "last at " + (pos / 60) + ":" + String.format("%02d", pos % 60)
                        updateDiag()
                    }
                }
            }
        })
        // pick the PC's cleaned sound from the very first moment (otherwise the film's own sound, WITH the music,
        // can play for a few seconds until the choice below switches over)
        p.trackSelectionParameters = p.trackSelectionParameters.buildUpon()
            .setPreferredAudioMimeType(s.pcAudioMime)
            .build()
        p.trackSelectionParameters = p.trackSelectionParameters.buildUpon()
            .setTrackTypeDisabled(C.TRACK_TYPE_TEXT, shownSubs() != "site")
            .build()
        shownSub = null
        toldPcSubs = ""
        p.setMediaSource(MergingMediaSource(video, audio), (s.startSeconds * 1000).toLong())
        p.prepare()
        p.playWhenReady = true
        playerView.player = p
        player = p
        applySubs()
        refreshOverlay()
        controlsVisible = false
        refreshOverlay()
    }

    /** The picture's own sound (with the music) is switched off: the PC's cleaned audio plays instead. */
    private fun preferPcAudio(p: ExoPlayer, tracks: Tracks) {
        val groups = tracks.groups.filter { it.type == C.TRACK_TYPE_AUDIO }
        if (groups.size < 2) return
        val pc = groups.firstOrNull { g ->
            (0 until g.length).any { g.getTrackFormat(it).sampleMimeType == (current?.pcAudioMime ?: MimeTypes.AUDIO_RAW) }
        } ?: return
        if (pc.isSelected) return
        p.trackSelectionParameters = p.trackSelectionParameters.buildUpon()
            .setOverrideForType(TrackSelectionOverride(pc.mediaTrackGroup, 0))
            .build()
    }
}
