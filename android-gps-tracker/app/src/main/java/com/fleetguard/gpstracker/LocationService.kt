package com.fleetguard.gpstracker

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Intent
import android.app.PendingIntent
import android.media.AudioManager
import android.media.ToneGenerator
import android.os.IBinder
import com.google.android.gms.location.*
import kotlinx.coroutines.*
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.util.concurrent.TimeUnit
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

class LocationService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val client = OkHttpClient.Builder().callTimeout(8, TimeUnit.SECONDS).build()
    private lateinit var fused: FusedLocationProviderClient
    private var callback: LocationCallback? = null
    private var backend = ""
    private var grant = ""
    private var alertJob: Job? = null
    private var lastLocationTime = 0L
    private var lastSuccessLabel = "never"
    private val prefs by lazy { getSharedPreferences("tracker", MODE_PRIVATE) }
    private val stopAction = "com.fleetguard.gpstracker.STOP"
    override fun onCreate() { super.onCreate(); fused = LocationServices.getFusedLocationProviderClient(this); createChannel(); startForeground(7, notification("Pairing FleetGuard GPS")) }
    override fun onStartCommand(intent: Intent?, flags: Int, id: Int): Int {
        if (intent?.action == stopAction) { stopSelf(); return START_NOT_STICKY }
        backend = intent?.getStringExtra("backend") ?: prefs.getString("backend", "") ?: backend
        grant = prefs.getString("grant", "") ?: grant
        val code = intent?.getStringExtra("code")
        if (code != null) scope.launch { claim(code) } else if (grant.isNotEmpty()) requestLocations()
        return START_STICKY
    }
    private suspend fun claim(code: String) {
        try {
            val body = JSONObject().put("code", code).toString().toRequestBody("application/json".toMediaType())
            val response = client.newCall(Request.Builder().url("$backend/api/gps/mobile/native-claim").post(body).build()).execute()
            if (!response.isSuccessful) throw IllegalStateException("Pairing rejected (${response.code})")
            grant = JSONObject(response.body?.string() ?: "{}").getString("grant")
            prefs.edit().putString("backend", backend).putString("grant", grant).apply()
            getSystemService(NotificationManager::class.java).notify(7, notification("FleetGuard GPS active"))
            withContext(Dispatchers.Main) { requestLocations() }
            startAlerts()
        } catch (error: Exception) { getSystemService(NotificationManager::class.java).notify(7, notification("Pairing failed; retry from Tracker")) }
    }
    private fun requestLocations() {
        val request = LocationRequest.Builder(Priority.PRIORITY_HIGH_ACCURACY, 4000L).setMinUpdateIntervalMillis(3000L).setWaitForAccurateLocation(false).build()
        callback?.let { fused.removeLocationUpdates(it) }
        callback = object : LocationCallback() { override fun onLocationResult(result: LocationResult) { result.locations.forEach { send(it) } } }
        fused.requestLocationUpdates(request, callback!!, mainLooper)
    }
    private fun send(location: android.location.Location) { scope.launch {
        if (location.time <= lastLocationTime) return@launch
        try {
            // The backend mobile endpoint intentionally uses the same strict
            // payload as browser GPS: latitude/longitude, accuracy in metres,
            // and speed in metres/second. Do not send the dashboard output
            // names (lat/lng/accuracyM/speedKmh) here; those are response-only
            // fields and are rejected by DriverGPSUpdateIn(extra="forbid").
            val json = JSONObject()
                .put("latitude", location.latitude)
                .put("longitude", location.longitude)
                .put("accuracy", location.accuracy)
                .put("timestamp", java.time.Instant.ofEpochMilli(location.time).toString())
            if (location.hasSpeed()) json.put("speed", location.speed) else json.put("speed", JSONObject.NULL)
            if (location.hasBearing()) json.put("heading", location.bearing) else json.put("heading", JSONObject.NULL)
            client.newCall(Request.Builder().url("$backend/api/gps/mobile/location").header("X-GPS-Grant", grant).post(json.toString().toRequestBody("application/json".toMediaType())).build()).execute().use {
                if (it.isSuccessful) {
                    lastLocationTime = location.time
                    lastSuccessLabel = SimpleDateFormat("HH:mm:ss", Locale.getDefault()).format(Date(location.time))
                    getSystemService(NotificationManager::class.java).notify(7, notification("Live trip tracking active · last GPS $lastSuccessLabel"))
                } else if (it.code == 401 || it.code == 403) {
                    getSystemService(NotificationManager::class.java).notify(7, notification("GPS grant expired; pair again"))
                } else {
                    getSystemService(NotificationManager::class.java).notify(7, notification("GPS active · backend reconnecting"))
                }
            }
        } catch (_: Exception) { getSystemService(NotificationManager::class.java).notify(7, notification("GPS active · backend reconnecting")) }
    } }
    private fun startAlerts() {
        alertJob?.cancel()
        alertJob = scope.launch {
            while (isActive && grant.isNotEmpty()) {
                try {
                    val response = client.newCall(Request.Builder().url("$backend/api/gps/mobile/alerts").header("X-GPS-Grant", grant).get().build()).execute()
                    if (!response.isSuccessful) {
                        getSystemService(NotificationManager::class.java).notify(7, notification(if (response.code == 401 || response.code == 403) "GPS grant expired; pair again" else "GPS active · alerts reconnecting"))
                        if (response.code == 401 || response.code == 403) break
                        delay(2500L)
                        continue
                    }
                    val payload = JSONObject(response.body?.string() ?: "{}")
                    if (payload.optBoolean("active", false)) {
                        val reason = payload.optString("reason", "safety")
                        playWarning(reason)
                        getSystemService(NotificationManager::class.java).notify(7, notification("Safety warning: ${reason.replace('_', ' ')}"))
                    } else {
                        getSystemService(NotificationManager::class.java).notify(7, notification("FleetGuard GPS and safety monitoring active"))
                    }
                } catch (_: Exception) {
                    getSystemService(NotificationManager::class.java).notify(7, notification("FleetGuard GPS / safety alerts reconnecting"))
                }
                delay(2500L)
            }
        }
    }
    private fun playWarning(reason: String) {
        val tone = ToneGenerator(AudioManager.STREAM_ALARM, 100)
        tone.startTone(if (reason == "phone_use") ToneGenerator.TONE_CDMA_ALERT_CALL_GUARD else ToneGenerator.TONE_CDMA_ALERT_NETWORK_LITE, 700)
        scope.launch { delay(900L); tone.release() }
    }
    override fun onDestroy() { callback?.let { fused.removeLocationUpdates(it) }; alertJob?.cancel(); scope.cancel(); super.onDestroy() }
    override fun onBind(intent: Intent?): IBinder? = null
    private fun createChannel() { getSystemService(NotificationManager::class.java).createNotificationChannel(NotificationChannel("gps", "FleetGuard GPS", NotificationManager.IMPORTANCE_LOW)) }
    private fun notification(text: String): Notification {
        val open = PendingIntent.getActivity(this, 10, Intent(this, MainActivity::class.java), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val stop = PendingIntent.getService(this, 11, Intent(this, LocationService::class.java).setAction(stopAction), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        return Notification.Builder(this, "gps").setContentTitle("FleetGuard GPS Tracker").setContentText(text).setSmallIcon(android.R.drawable.ic_menu_mylocation).setOngoing(true).setContentIntent(open).addAction(Notification.Action.Builder(null, "Stop Tracking", stop).build()).build()
    }
}
