package com.fleetguard.gpstracker

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Bundle
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat

class MainActivity : ComponentActivity() {
    private lateinit var backend: EditText
    private lateinit var code: EditText
    private lateinit var status: TextView
    override fun onCreate(state: Bundle?) { super.onCreate(state)
        backend = EditText(this).apply { hint = "FleetGuard HTTPS URL"; setText("https://") }
        code = EditText(this).apply { hint = "One-time pairing code" }
        status = TextView(this).apply { text = "Enter the backend URL and pairing code from the driver dashboard." }
        val connect = Button(this).apply { text = "Pair and start GPS"; setOnClickListener { pair() } }
        val stop = Button(this).apply { text = "Stop GPS"; setOnClickListener { stopService(Intent(this@MainActivity, LocationService::class.java)); status.text = "GPS stopped" } }
        setContentView(LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(32, 48, 32, 32); addView(backend); addView(code); addView(connect); addView(stop); addView(status) })
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED) ActivityCompat.requestPermissions(this, arrayOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.POST_NOTIFICATIONS), 40)
    }
    private fun pair() {
        val base = backend.text.toString().trim().trimEnd('/')
        if (!base.startsWith("https://")) { status.text = "Use the trusted HTTPS backend address."; return }
        if (code.text.toString().trim().length < 32) { status.text = "Enter the complete pairing code."; return }
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED) { status.text = "Allow precise location, then try again."; return }
        startForegroundService(Intent(this, LocationService::class.java).apply { putExtra("backend", base); putExtra("code", code.text.toString().trim()) })
        status.text = "Pairing… keep this app visible until permission is granted."
    }
}
