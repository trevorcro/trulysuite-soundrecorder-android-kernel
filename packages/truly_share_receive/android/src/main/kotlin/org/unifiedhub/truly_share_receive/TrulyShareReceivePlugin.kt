package org.unifiedhub.truly_share_receive

import android.content.Intent
import io.flutter.embedding.engine.plugins.FlutterPlugin
import io.flutter.embedding.engine.plugins.activity.ActivityAware
import io.flutter.embedding.engine.plugins.activity.ActivityPluginBinding
import io.flutter.plugin.common.MethodChannel
import io.flutter.plugin.common.PluginRegistry

/**
 * What was shared to the app ([ShareReceiveActivity]), handed to Dart on
 * `trulysuite/share_receive`:
 *
 *     pending -> what the app was opened to share ([ShareReceive.take]), once
 *     shared(map) -> (to Dart) the app, already running, was shared to
 */
class TrulyShareReceivePlugin : FlutterPlugin, ActivityAware, PluginRegistry.NewIntentListener {
    private var channel: MethodChannel? = null
    private var activity: ActivityPluginBinding? = null

    /** What the app was opened to share, until Dart asks. */
    private var pending: Map<String, Any?>? = null

    override fun onAttachedToEngine(binding: FlutterPlugin.FlutterPluginBinding) {
        channel = MethodChannel(binding.binaryMessenger, ShareReceive.CHANNEL).also {
            it.setMethodCallHandler { call, result ->
                when (call.method) {
                    "pending" -> {
                        result.success(pending)
                        pending = null
                    }
                    else -> result.notImplemented()
                }
            }
        }
    }

    override fun onDetachedFromEngine(binding: FlutterPlugin.FlutterPluginBinding) {
        channel?.setMethodCallHandler(null)
        channel = null
    }

    override fun onAttachedToActivity(binding: ActivityPluginBinding) {
        attach(binding)
        ShareReceive.take(binding.activity.intent)?.let { pending = it }
    }

    // A rotation: the same intent, already taken.
    override fun onReattachedToActivityForConfigChanges(binding: ActivityPluginBinding) = attach(binding)

    override fun onDetachedFromActivityForConfigChanges() = detach()

    override fun onDetachedFromActivity() = detach()

    private fun attach(binding: ActivityPluginBinding) {
        activity = binding
        binding.addOnNewIntentListener(this)
    }

    private fun detach() {
        activity?.removeOnNewIntentListener(this)
        activity = null
    }

    override fun onNewIntent(intent: Intent): Boolean {
        val shared = ShareReceive.take(intent) ?: return false
        channel?.invokeMethod("shared", shared)
        return false
    }
}
