package org.unifiedhub.truly_share_receive

import android.app.Activity
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.OpenableColumns
import android.util.Log
import android.webkit.MimeTypeMap
import java.io.File

/**
 * What another app shares to ours through Android's share sheet
 * (ACTION_SEND / ACTION_SEND_MULTIPLE): words, and files copied into the
 * app's cache here, while the sharing app's read grant lasts, each keeping
 * its own name. The one copy of this since 2026-12-18 (the user: "sound
 * recorder - allow it to accept sharing to it ... same with media editor";
 * moved out of truly_sms's SmsShare.kt, which it was born in, 2026-10-27).
 *
 * The app's own screen is then opened with [ACTION] and what came; the
 * plugin ([TrulyShareReceivePlugin]) hands it to Dart, once.
 *
 * No permission: the share carries a read grant for each file it names.
 */
object ShareReceive {
    private const val TAG = "ShareReceive"
    const val CHANNEL = "trulysuite/share_receive"
    const val ACTION = "org.unifiedhub.truly_share_receive.SHARED"
    private const val EXTRA_TEXT = "truly.share.text"
    private const val EXTRA_PATHS = "truly.share.paths"
    private const val EXTRA_NAMES = "truly.share.names"
    private const val EXTRA_MIMES = "truly.share.mimes"
    private const val EXTRA_LEFT_OUT = "truly.share.leftOut"
    private const val EXTRA_SHORTCUT = "truly.share.shortcutId"
    private const val EXTRA_VIA = "truly.share.via"

    /**
     * Android's direct-share shortcut id on a share made to one of the app's
     * sharing shortcuts (Intent.EXTRA_SHORTCUT_ID, ShortcutManagerCompat's
     * too; the literal, so no androidx is needed here).
     */
    private const val ANDROID_SHORTCUT_ID = "android.intent.extra.shortcut.ID"

    /**
     * The app's manifest may cap a file's size on [ShareReceiveActivity]
     * (meta-data, bytes; truly_sms: 100 MB, more than a text carries); a
     * larger one is left out, not copied. None: no cap but the room left.
     */
    const val META_MAX_BYTES = "truly.share.maxBytes"

    /**
     * The app's manifest may ask for plain file names (meta-data, true):
     * only A-Z, a-z, 0-9, '.', '_' and '-', the rest '_' (truly_sms: a
     * picture message's part names). Else a name is kept as it came, only
     * what no file name may hold taken out.
     */
    const val META_PLAIN_NAMES = "truly.share.plainNames"

    /** What the app's manifest asks of [ShareReceiveActivity]. */
    class Rules(val maxBytes: Long, val plainNames: Boolean)

    /** The app's own screen, opened with what [came] shared; null when nothing came. */
    fun onward(context: Context, came: Intent, rules: Rules): Intent? {
        val subject = came.getStringExtra(Intent.EXTRA_SUBJECT)?.trim().orEmpty()
        var text = came.getCharSequenceExtra(Intent.EXTRA_TEXT)?.toString()?.trim().orEmpty()
        if (subject.isNotEmpty() && !text.contains(subject)) {
            text = if (text.isEmpty()) subject else "$subject\n$text"
        }
        val uris = streams(came)
        val folder = File(context.cacheDir, "shared_in").apply { mkdirs() }
        tidy(folder)
        val paths = ArrayList<String>()
        val names = ArrayList<String>()
        val mimes = ArrayList<String>()
        var leftOut = 0
        val stamp = System.currentTimeMillis()
        uris.forEachIndexed { i, uri ->
            val copied = copy(context, uri, came.type, File(folder, "$stamp-$i"), rules)
            if (copied == null) {
                leftOut++
            } else {
                paths.add(copied.path)
                names.add(copied.name)
                mimes.add(copied.mime)
            }
        }
        if (text.isEmpty() && paths.isEmpty() && leftOut == 0) return null
        val launch = context.packageManager.getLaunchIntentForPackage(context.packageName)
            ?: Intent().setPackage(context.packageName)
        return launch
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
            .setAction(ACTION)
            .putExtra(EXTRA_TEXT, text)
            .putStringArrayListExtra(EXTRA_PATHS, paths)
            .putStringArrayListExtra(EXTRA_NAMES, names)
            .putStringArrayListExtra(EXTRA_MIMES, mimes)
            .putExtra(EXTRA_LEFT_OUT, leftOut)
            // Where in the share sheet it was aimed (2026-12-22, Truly One):
            // a sharing shortcut's id, and the entry picked (an
            // activity-alias's own class name, e.g. ".ShareToBroadcast").
            .putExtra(EXTRA_SHORTCUT, came.getStringExtra(ANDROID_SHORTCUT_ID).orEmpty())
            .putExtra(EXTRA_VIA, came.component?.className.orEmpty())
    }

    /**
     * What [intent] shared, for Dart (text, paths, names, mimes, leftOut),
     * or null when it is no share. Taken once: the intent is made a plain
     * opening, so a second look (a rotation, Recents) shares nothing again.
     */
    fun take(intent: Intent?): Map<String, Any?>? {
        if (intent == null || intent.action != ACTION) return null
        if ((intent.flags and Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY) != 0) return null
        val shared = mapOf(
            "text" to intent.getStringExtra(EXTRA_TEXT).orEmpty(),
            "paths" to (intent.getStringArrayListExtra(EXTRA_PATHS) ?: arrayListOf<String>()),
            "names" to (intent.getStringArrayListExtra(EXTRA_NAMES) ?: arrayListOf<String>()),
            "mimes" to (intent.getStringArrayListExtra(EXTRA_MIMES) ?: arrayListOf<String>()),
            "leftOut" to intent.getIntExtra(EXTRA_LEFT_OUT, 0),
            "shortcutId" to intent.getStringExtra(EXTRA_SHORTCUT).orEmpty(),
            "via" to intent.getStringExtra(EXTRA_VIA).orEmpty(),
        )
        intent.action = Intent.ACTION_MAIN
        intent.removeExtra(EXTRA_TEXT)
        intent.removeExtra(EXTRA_PATHS)
        intent.removeExtra(EXTRA_NAMES)
        intent.removeExtra(EXTRA_MIMES)
        intent.removeExtra(EXTRA_LEFT_OUT)
        intent.removeExtra(EXTRA_SHORTCUT)
        intent.removeExtra(EXTRA_VIA)
        return shared
    }

    /** What the app's manifest asks of [activity] (its meta-data); none: no cap, names as they came. */
    fun rulesOf(context: Context, activity: ComponentName): Rules = try {
        val meta = context.packageManager.getActivityInfo(activity, PackageManager.GET_META_DATA).metaData
        Rules(
            maxBytes = meta?.getInt(META_MAX_BYTES, 0)?.toLong() ?: 0L,
            plainNames = meta?.getBoolean(META_PLAIN_NAMES, false) ?: false,
        )
    } catch (e: Exception) {
        Rules(0L, false)
    }

    /** The files [came] shares: EXTRA_STREAM (one or a list), else its ClipData. */
    private fun streams(came: Intent): List<Uri> {
        val found = LinkedHashSet<Uri>()
        try {
            if (came.action == Intent.ACTION_SEND_MULTIPLE) {
                val list: List<Uri>? = if (Build.VERSION.SDK_INT >= 33) {
                    came.getParcelableArrayListExtra(Intent.EXTRA_STREAM, Uri::class.java)
                } else {
                    @Suppress("DEPRECATION")
                    came.getParcelableArrayListExtra<Uri>(Intent.EXTRA_STREAM)
                }
                list?.let { found.addAll(it) }
            } else {
                val one: Uri? = if (Build.VERSION.SDK_INT >= 33) {
                    came.getParcelableExtra(Intent.EXTRA_STREAM, Uri::class.java)
                } else {
                    @Suppress("DEPRECATION")
                    came.getParcelableExtra(Intent.EXTRA_STREAM)
                }
                one?.let { found.add(it) }
            }
        } catch (e: Exception) {
            Log.w(TAG, "streams: $e")
        }
        if (found.isEmpty()) {
            came.clipData?.let { clip ->
                for (i in 0 until clip.itemCount) clip.getItemAt(i).uri?.let { found.add(it) }
            }
        }
        return found.toList()
    }

    private class Copied(val path: String, val name: String, val mime: String)

    /**
     * [uri] copied into its own [folder] under its own name (made safe for
     * a file name, an extension added from its type when it has none):
     * its path, name and type, or null when it could not be read or is
     * over the cap in [rules].
     */
    private fun copy(context: Context, uri: Uri, sharedType: String?, folder: File, rules: Rules): Copied? {
        val maxBytes = rules.maxBytes
        var copy: File? = null
        return try {
            val resolver = context.contentResolver
            var name: String? = null
            var size = -1L
            if (uri.scheme == "content") {
                resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE), null, null, null)
                    ?.use {
                        if (it.moveToFirst()) {
                            val n = it.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                            val s = it.getColumnIndex(OpenableColumns.SIZE)
                            if (n >= 0) name = it.getString(n)
                            if (s >= 0 && !it.isNull(s)) size = it.getLong(s)
                        }
                    }
            }
            if (maxBytes > 0 && size > maxBytes) return null
            var fileName = (name ?: uri.lastPathSegment ?: "shared")
                .substringAfterLast('/')
                .replace(Regex(if (rules.plainNames) "[^A-Za-z0-9._-]" else "[\\\\:*?\"<>|\\x00-\\x1f]"), "_")
                .trim()
                .ifEmpty { "shared" }
            var mime = resolver.getType(uri)
            val ext = fileName.substringAfterLast('.', "").lowercase()
            if (mime.isNullOrEmpty() || mime == "application/octet-stream") {
                mime = MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext)
                    ?: sharedType?.takeIf { !it.contains('*') }
                    ?: "application/octet-stream"
            }
            if (ext.isEmpty()) {
                MimeTypeMap.getSingleton().getExtensionFromMimeType(mime)?.let { fileName = "$fileName.$it" }
            }
            if (fileName.length > 120) {
                val dot = fileName.lastIndexOf('.')
                val tail = if (dot > 0 && fileName.length - dot <= 10) fileName.substring(dot) else ""
                fileName = fileName.take(120 - tail.length) + tail
            }
            folder.mkdirs()
            val into = File(folder, fileName)
            copy = into
            val input = resolver.openInputStream(uri) ?: return null
            input.use { from -> into.outputStream().use { to -> from.copyTo(to) } }
            if (maxBytes > 0 && into.length() > maxBytes) {
                folder.deleteRecursively()
                return null
            }
            Copied(into.absolutePath, fileName, mime)
        } catch (e: Exception) {
            // Unreadable, or the phone is full: nothing half-copied is left.
            Log.w(TAG, "copy $uri: $e")
            copy?.parentFile?.deleteRecursively()
            null
        }
    }

    /** Copies from earlier shares, gone after a day. */
    private fun tidy(folder: File) {
        val dayAgo = System.currentTimeMillis() - 24L * 60 * 60 * 1000
        folder.listFiles()?.forEach { if (it.lastModified() < dayAgo) it.deleteRecursively() }
    }
}

/**
 * Android's share sheet's door into the app (ACTION_SEND and
 * ACTION_SEND_MULTIPLE): copies what came ([ShareReceive.onward]) off the
 * main thread, opens the app's own screen with it, and is gone. No window
 * of its own. Declared in this package's manifest with no intent filter:
 * each app gives it the filters (the MIME types it takes) in its own
 * manifest, which the merger adds to this one.
 */
class ShareReceiveActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val came = intent
        if (came == null) {
            finish()
            return
        }
        val context = applicationContext
        val rules = ShareReceive.rulesOf(context, ComponentName(this, ShareReceiveActivity::class.java))
        Thread {
            val onward = try {
                ShareReceive.onward(context, came, rules)
            } catch (e: Exception) {
                Log.w("ShareReceive", "share: $e")
                null
            }
            runOnUiThread {
                try {
                    if (onward != null) startActivity(onward)
                } catch (e: Exception) {
                    Log.w("ShareReceive", "open: $e")
                } finally {
                    finish()
                }
            }
        }.start()
    }
}
