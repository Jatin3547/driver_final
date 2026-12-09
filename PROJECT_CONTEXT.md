# FleetGuard project context

FleetGuard runs a React/Vite manager and driver portal, a FastAPI backend, and a local SQLite database by default. The evidence workflow is documented here for project transfers. See [PROJECT_STATUS_REPORT.md](PROJECT_STATUS_REPORT.md) for the broader project and [PROJECT_AUDIT.md](PROJECT_AUDIT.md) for the transfer findings.

## Run on Windows and share phone GPS

For laptop-only use, start FleetGuard with `start_all.bat`. For a laptop and phone on the same trusted Wi-Fi network or hotspot, run the following from the project folder in PowerShell. Install mkcert first using its Windows instructions. [mkcert installation and mobile trust](https://github.com/FiloSottile/mkcert#readme)

```powershell
$fleetguardLan = Read-Host 'Laptop IPv4 address from ipconfig'
New-Item -ItemType Directory -Force certs.local | Out-Null
mkcert -install
mkcert -cert-file certs.local/fleetguard.pem -key-file certs.local/fleetguard-key.pem $fleetguardLan
$env:FLEETGUARD_VITE_HOST = $fleetguardLan
$env:FLEETGUARD_TLS_CERT = Join-Path $PWD 'certs.local/fleetguard.pem'
$env:FLEETGUARD_TLS_KEY = Join-Path $PWD 'certs.local/fleetguard-key.pem'
$env:VITE_API_BASE_URL = '/api'
$env:VITE_USE_MOCK = 'false'
.\start_all.bat
```

1. Use the same address on the laptop and phone, `https://<laptop IPv4>:5173`. Keep FastAPI on loopback. Vite proxies HTTP API requests and WebSockets on the trusted HTTPS origin. If a private-network firewall blocks the phone, allow TCP 5173 on that private network for the local subnet only. Use `GPS_MODE=live` in `backend/.env` to disable fleet-wide demo positions. The driver's explicit **Simulated GPS** option remains available for a test trip.
2. Use `mkcert -CAROOT` to find `rootCA.pem`. Copy only that certificate to the phone. Install it as a trusted CA. On iOS, also enable full trust in Certificate Trust Settings. On Android, use the device's CA certificate installation option and verify the browser trusts it. If the phone cannot trust user CAs, use a managed HTTPS hostname and certificate approved for that device. Keep `rootCA-key.pem` and the server private key on the laptop. [Apple certificate trust](https://support.apple.com/en-us/102390) · [mkcert mobile instructions](https://github.com/FiloSottile/mkcert#mobile-devices)
3. On the laptop, sign in as the driver. Enter a destination, choose **Webcam** or **DroidCam**, and press **Start Trip**. Webcam automatically uses browser geolocation. DroidCam automatically selects phone GPS and displays a one-time phone link; open it on the same phone, sign in as the same driver, and allow location access. The invitation expires after five minutes and is consumed once. The phone's scoped grant lasts at most 12 hours and ends when the trip ends. Refreshing the same phone tab can reuse its grant. After a backend restart, create a new link.
4. As a manager, open **GPS Tracking**. Select the vehicle, then the trip to see its real GPS points. End the trip on the laptop and confirm the phone disconnects, the marker stays at its last position, and the trip route is still selectable after refreshing or restarting. **Current Device GPS** uses the browser on the laptop or other device where the driver dashboard is open.

For a reconnection check while parked, deny the location permission once and confirm the dashboard does not show LIVE GPS. Allow location in the browser settings, then use **Retry GPS**. Briefly disconnect the phone from Wi-Fi, wait past the stale threshold, and reconnect on the same page. If the laptop's network address changes, regenerate the HTTPS certificate for the new address and update the Vite bind address.

Keep the phone browser visible while sharing. A locked screen, background tab, weak signal, or suspended app can pause fixes. FleetGuard marks an old position stale and resumes accepting valid updates if the same trip and connection remain active. [Browser geolocation requirements](https://developer.mozilla.org/en-US/docs/Web/API/Geolocation_API) · [Geolocation visibility behavior](https://www.w3.org/TR/geolocation/)

## Camera options and simultaneous use

## Native Android GPS tracker

The repository now includes `android-gps-tracker`, a Kotlin companion app for phones that must provide GPS while DroidCam is running. It uses Google Fused Location Provider in a location foreground service, posts only to `/api/gps/mobile/location` with the short-lived trip grant, and shows an ongoing notification. It does not contain the driver dashboard or camera controls.

Build and install:

```powershell
cd android-gps-tracker
gradlew.bat assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

Android Studio with SDK 35, Android build-tools, JDK 17, and an emulator/device with USB debugging are required. If `gradlew.bat` or the Android SDK is unavailable, install Android Studio and accept the SDK licenses before building. On the phone, enter the laptop's trusted HTTPS FleetGuard address (for example `https://<laptop-ip>:5173` is the web origin; use the proxied API origin configured by the app), paste the one-time pairing code from the driver dashboard, grant precise location and notifications, and press **Pair and start GPS**. Keep the foreground notification visible. The code is five-minute, single-use; the returned grant is trip-scoped and rejected after End Trip. Android background/Doze and vendor battery policies can still delay fixes, so disable battery optimization for FleetGuard GPS Tracker when continuous tracking is required.

1. To use a phone camera, install the DroidCam phone app and Windows client. Connect them by USB or trusted Wi-Fi, enter the IP and port shown by the phone in Trip setup, then choose **DroidCam** and press **Start Trip**. FleetGuard selects the DroidCam virtual webcam and starts AI monitoring with the trip. [DroidCam Windows setup](https://droidcam.app/windows/)
2. While parked, trigger a qualifying event for each source. Wait for the clip to finish, stop the camera, select the other source, and restart. Confirm AI signals, warnings, the matching incident, and playback. Switching is held until the current clip has been captured. Unplugging a camera can interrupt capture. Reconnect it and use **Start AI monitoring** to resume.
3. For the separate manager network preview, optionally configure `DROIDCAM_STREAM_URL` in `backend/.env` using the address advertised by the phone, typically its `/video` endpoint for supported DroidCam modes. Restart the backend and choose DroidCam in Monitoring. Only manager accounts can open the preview. [DroidCam network video guidance](https://droidcam.app/help/)
4. To test one phone doing both jobs, start DroidCam and then bring the paired GPS page to the foreground. Watch the camera preview and the manager's last GPS update together, then test switching apps and locking the screen. If either feed pauses, keep the phone browser visible and use the laptop webcam, or dedicate a second device to the camera. DroidCam supplies video independently of the phone's browser location updates.

## Remote Tailscale networking

Tailscale 1.106.4 is installed at `C:\Program Files\Tailscale\tailscale.exe`. This laptop reports Tailscale IPv4 `100.120.85.97` and private DNS name `desktop-gh5n0p9.tail2be606.ts.net`. Install Tailscale on the Android phone from Google Play and sign in to the same tailnet; do not share auth keys.

Run `start_remote_fleetguard.bat` to start the loopback backend/frontend. A tailnet administrator must approve Tailscale Serve at the URL printed by `tailscale serve --bg http://127.0.0.1:5173`; then use the HTTPS `*.ts.net` URL shown by `tailscale serve status` in the Android GPS Tracker. This avoids public forwarding and Ngrok. Use the phone's Tailscale `100.x.y.z` address and DroidCam port only in the explicit DroidCam fields.

## Evidence storage

- The default store is `backend/data/evidence`. Set `EVIDENCE_STORAGE_DIR` to use a different directory. Relative settings resolve from `backend`, regardless of the terminal directory.
- The driver browser buffers a clip and uploads it to the authenticated driver evidence endpoint. The backend checks that the incident belongs to the driver's linked profile. Browser and server-camera captures produce H.264 MP4s for review. FFmpeg comes from `FFMPEG_PATH`, the system PATH, or `imageio-ffmpeg`.
- SQLite stores evidence and incident IDs, relative media keys, and evidence metadata. Browser uploads write to the evidence root and server-camera clips use `videos/` and `snapshots/`. The backend creates directories as needed, resolves references within the evidence store, and serves files through manager-authorized API endpoints. Manager media elements can authenticate with the supported query token and seek via HTTP byte ranges.
- The driver browser owns recording for detector responses from `POST /api/monitoring/my-camera-frame`. Each returned incident ID gets its own capture window on the same continuous camera recorder. The browser collects approximately five seconds before and ten seconds after the trigger and flushes the final chunk before posting. Closely spaced incidents can produce overlapping clips.
- When transferring the project, include an SQLite backup and the complete evidence directory with its internal layout. If the receiving laptop uses a different custom storage location, update `EVIDENCE_STORAGE_DIR` for that laptop. Set `VITE_USE_MOCK=false` and use the backend API base ending in `/api`.

## Repair transferred references

From `backend` using the project Python environment:

```powershell
python -m app.db.repair_evidence_paths
python -m app.db.repair_evidence_paths --apply
```

With a custom store or database, pass `--storage-dir` or `--database`. The first command reports recoverable and missing files. The second makes a timestamped SQLite backup and updates verified storage references in a transaction. It also reports unresolved records. Run it again after restoring the original media to the configured evidence store. For a stale absolute video reference, the command requires a unique same-name file whose SHA-256 matches the database. Absolute snapshot references that cannot be verified stay unresolved. Media files and unrelated metadata are preserved.

## Verify one real-camera incident

1. Set `EVIDENCE_DIAGNOSTICS=true` in `backend/.env`, then restart the backend and frontend. In the driver and manager browser consoles, run `localStorage.setItem('fleetguard:evidence-debug', '1')` and reload. Filter the console for `[fleetguard:evidence]` and enable **Preserve log** in Network.
2. Sign in as a driver in one browser profile and as a manager in another. Start AI monitoring while parked. Confirm `camera_stream_ready`, `recorder_initialized`, `rolling_buffer_started`, and nonzero `recorder_chunk` entries. Let it buffer for at least five seconds.
3. Reproduce a qualifying detection while parked and note the ID in `incident_received`. Leave the camera running for at least 12 more seconds. Look for `clip_triggered`, `post_event_started`, `clip_flush_requested`, `clip_ready` with a nonzero byte count, `upload_started`, and `upload_response`. Network should show `POST /api/evidence/driver-upload/<incident-id>` with a video form part and HTTP 201. The frontend also confirms whether the returned evidence status is available.
4. Match the ID in backend logs through `browser_incident_created`, `driver_upload_received`, `upload_staged`, `video_saved`, and `evidence_committed`. Confirm the file under the configured evidence root matches the logged storage key and byte count.
5. Open that same incident in the manager Incident details panel. Look for `manager_evidence_metadata` with status `available` or `manager_evidence_event` if it was already open. Press Play, seek, and download. Network shows the authenticated stream as HTTP 200 or 206.

If dispatch stops before `clip_triggered`, compare the incident ID in the frame response and the backend log. If it stops before `clip_ready`, check `clip_failed`, recorder support, chunks, and whether the camera stopped. If the POST fails, capture its status and response detail. If a file is saved but no row appears, check `upload_failed` and the commit stage. If it commits but the player fails, look at `manager_video_failed` and stream status. Media URLs can contain a token. Share the incident ID, stage, status, and error without the query string or footage.

Turn diagnostics off with `localStorage.removeItem('fleetguard:evidence-debug')` in both profiles and set `EVIDENCE_DIAGNOSTICS=false` before restarting the backend.

## DroidCam active-trip capture

For `cameraMode=droidcam`, the authenticated trip start selects the configured
network URL on the single backend `CameraManager`. The driver dashboard uses
`GET /api/monitoring/my-camera-preview` with the JWT to poll JPEG frames from
that same capture session. It must not start `/my-camera-session` or open a
second DroidCam virtual-webcam connection. The shared camera frames feed live
AI inference, the rolling evidence buffer, and the preview. Webcam trips retain
the browser MediaStream/session path. Ending a DroidCam trip stops the backend
camera worker and releases the stream.

Camera host and port are persisted on new trips (`camera_host`/`camera_port`)
with non-destructive migrations. Existing active DroidCam trips without those
columns use the authorized `DROIDCAM_STREAM_URL` as a recovery fallback when
the authenticated preview is requested.

## Authentication availability

The login request is an OAuth2 form POST to `/api/auth/login`. The frontend
uses the same-origin `/api` proxy for the Tailscale HTTPS URL and bounds login
and session-restoration requests to 10 seconds. A proxy or backend outage now
produces a visible timeout/network error and clears the `Signing in…` state;
camera and GPS startup are not part of authentication.

Detector initialization and DroidCam source switching from trip/manager
endpoints are dispatched to Starlette's worker threadpool. MediaPipe/YOLO model
loading or network-camera setup therefore cannot monopolize the FastAPI event
loop while authentication, health, GPS, or other REST requests are handled.
The standard Windows launcher runs one stable Uvicorn process; hot reload is
opt-in with `FLEETGUARD_RELOAD=1` because the Windows reloader can fail to spawn
correctly in packaged or managed environments.

If port 8000 is unavailable, inspect the listener before starting another
backend. A stale FleetGuard Uvicorn process from a different Python
installation can hold the port while the visible launcher appears to exit.

## Live Driving Signals synchronization

The DroidCam preview and the signal cards use separate authenticated endpoints:
`/monitoring/my-camera-preview` returns a JPEG from the shared backend camera,
while `/monitoring/my-status` returns the detector snapshot. The latter now
recognizes an active DroidCam trip and returns that same live detector status;
it no longer reports `Camera session stopped` merely because no browser camera
session exists. Webcam trips still use the browser-session status path, and
the returned signals remain the detector's actual values (no simulation or
threshold changes).

## Backend responsiveness under camera load

Live camera initialization and inference are blocking CPU/network operations.
The WebSocket broadcast loop dispatches detector initialization, status reads,
and frame analysis to worker threads so the FastAPI event loop remains
responsive for authentication, health, GPS, and trip APIs. Detector creation is
serialized, and DroidCam's MJPEG reader uses bounded socket reads and safe
cleanup. If the phone is offline, the camera reports reconnecting/error while
the rest of FleetGuard continues operating.

The Windows launchers probe `/openapi.json` before starting Uvicorn. They reuse
a healthy FleetGuard backend, report an unresponsive port holder without
killing it, and point to `recover_backend.bat` for an explicit operator-
confirmed recovery.

## Webcam and DroidCam inference parity

After frame acquisition, both camera modes use the same MediaPipe, EAR, MAR,
head-pose, temporal tracking, thresholds, safety-event, alarm, and evidence
logic. The server DroidCam path now runs YOLO phone detection synchronously on
the exact current frame, matching the browser Webcam path; this avoids stale
phone results caused by the former asynchronous result slot under Tailscale
latency. Diagnostics expose frame dimensions, incoming FPS, frame age, and
phone filtering/rejection details without changing thresholds.

## Buzzer and incident reliability

Continuous warnings are driven only by fresh live/browser monitoring status:
the camera must be active and the status timestamp must be no older than three
seconds. Stale warnings cannot keep beeping after recovery, disconnection, or
trip end. The backend AI loop also continues processing active camera trips
when no manager WebSocket is connected, so safety events, incidents, and
evidence are persisted independently of dashboard subscription state.

## Backend diagnostic logs

The backend writes rotating operational logs to
`backend/data/fleetguard.log` and native/thread fault dumps to
`backend/data/fleetguard-faulthandler.log`. These files contain startup,
shutdown, asyncio exception, camera, AI, database, and WebSocket diagnostics,
but never passwords, JWTs, or video contents. Vite proxy `ECONNREFUSED` means
the backend was unavailable; use these logs and the listener PID to distinguish
an intentional restart, a port conflict, or an actual crash.

## Camera ownership before a trip

FleetGuard does not open the phone's DroidCam stream at backend startup,
dashboard load, camera-mode selection, or IP/port entry. The live detector is
created only for an authenticated browser camera session or an active trip
whose persisted camera mode is `droidcam`; stale trips without a camera mode
are ignored. Diagnostics report `monitoringState=inactive` and
`cameraStatus=stopped` when no such owner exists.

The DroidCam mobile app may show its own local preview when opened. That is
separate from FleetGuard's network connection. Windows TCP inspection of the
configured phone endpoint is the authoritative check for FleetGuard ownership.

## Backend-owned DroidCam trip monitoring

An active `camera_mode=droidcam` trip is the authoritative owner of the shared
server camera. The background monitoring loop resolves the driver and vehicle
from that persisted trip and runs the same live MediaPipe/YOLO pipeline for
that driver; it is not restricted to the seed `DRV-001` identity. The loop
continues when the driver's browser session, tab, WebSocket, or JWT disappears.
Incidents are committed by `safety_engine.process_detection`, and live-camera
evidence is scheduled from the shared rolling frame buffer by the backend
incident recorder. Manager tabs only consume the authenticated preview/feed;
they do not start a second camera or browser evidence recorder.

Driver logout therefore clears browser authentication and local subscriptions
only. It does not call the browser-camera stop endpoint for a DroidCam trip or
end the trip. The active trip remains the explicit lifetime boundary: End Trip
marks it completed, stops the shared camera worker, and prevents further
automatic reconnection. The driver dashboard records an active DroidCam trip
locally and asks for confirmation before logout so the monitoring continuation
is explicit. Browser Webcam trips retain their existing browser-session and
MediaRecorder lifecycle.
## Central monitoring metadata and Android alerts

Live DroidCam status responses carry authoritative trip/session identity,
camera mode/source, and last-inference metadata. Fleet managers use an
authenticated single-frame preview endpoint; the browser never embeds the
phone's HTTP stream directly. Manager monitoring is view-only and silent, and
incidents persist their camera source. The paired Android GPS service polls a
grant-scoped alert endpoint for fresh driver warnings; GPS and camera ownership
remain independent.
## Mobile GPS payload contract

The native Android tracker posts to `/api/gps/mobile/location` using the
strict request fields `latitude`, `longitude`, `accuracy`, `speed`, `heading`,
and timezone-aware `timestamp`. The API response uses different display names
(`lat`, `lng`, `accuracyM`, and `speedKmh`); those response aliases must not be
sent back to the request endpoint. The tracker runs from the foreground
location service and its trip-scoped grant remains independent of the driver
website session.
