# FleetGuard GPS Tracker

Minimal Kotlin Android companion for the active FleetGuard trip. It pairs with a five-minute code, exchanges it for a trip-scoped grant, then sends precise Fused Location Provider fixes every 3–5 seconds from a foreground service.

Build from a machine with Android Studio/SDK 35, build-tools, JDK 17, and Gradle available:

```powershell
gradlew.bat assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

Use the trusted HTTPS FleetGuard API origin, paste the one-time code shown by the driver dashboard, and grant precise location plus notifications. The app has no camera or dashboard. End Trip causes the API to reject further fixes; stop the service if the phone is no longer needed.
