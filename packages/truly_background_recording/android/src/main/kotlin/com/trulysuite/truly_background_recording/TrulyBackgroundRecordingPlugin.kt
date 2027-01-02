package com.trulysuite.truly_background_recording

import android.content.Context
import android.content.Intent
import androidx.core.content.ContextCompat
import io.flutter.embedding.engine.plugins.FlutterPlugin
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel

/** trulysuite/background_recording: start / stop the RecordingService. */
class TrulyBackgroundRecordingPlugin : FlutterPlugin, MethodChannel.MethodCallHandler {
    private lateinit var channel: MethodChannel
    private lateinit var context: Context

    override fun onAttachedToEngine(binding: FlutterPlugin.FlutterPluginBinding) {
        context = binding.applicationContext
        channel = MethodChannel(binding.binaryMessenger, "trulysuite/background_recording")
        channel.setMethodCallHandler(this)
    }

    override fun onDetachedFromEngine(binding: FlutterPlugin.FlutterPluginBinding) {
        channel.setMethodCallHandler(null)
    }

    override fun onMethodCall(call: MethodCall, result: MethodChannel.Result) {
        when (call.method) {
            "start" -> {
                val intent = Intent(context, RecordingService::class.java)
                    .putExtra(RecordingService.TITLE, call.argument<String>("title") ?: "Recording")
                try {
                    ContextCompat.startForegroundService(context, intent)
                    result.success(true)
                } catch (e: Exception) {
                    result.error("start", e.message, null)
                }
            }
            "stop" -> {
                context.stopService(Intent(context, RecordingService::class.java))
                result.success(true)
            }
            else -> result.notImplemented()
        }
    }
}
