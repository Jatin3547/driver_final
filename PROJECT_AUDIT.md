# Evidence transfer audit

## Trip GPS, camera sources, and interface cleanup

Tailscale 1.106.4 was installed from the official Windows MSI. The laptop is authenticated and reports `100.120.85.97` / `desktop-gh5n0p9.tail2be606.ts.net`. Tailscale Serve is not yet enabled for this tailnet and requires administrator approval of the printed URL. No public forwarding or Ngrok configuration was added.

Trip setup is now the single driver workflow: destination search/selection, Webcam or DroidCam selection, optional DroidCam IP/port validation, Start Trip, automatic camera startup, and device-specific GPS startup. Webcam maps to browser device geolocation; DroidCam maps to the paired phone GPS link. End Trip stops the camera and location watcher after the backend closes ingestion. Destination coordinates and camera mode are persisted on `trips`.

The native `android-gps-tracker` companion was added for continuous phone GPS while DroidCam runs. It uses a foreground service and the existing trip-scoped grant; it does not duplicate the driver web UI. Native APK builds require Android Studio/SDK 35 and JDK 17, which are not installed in this Windows workspace, so source-level validation and backend contract tests are available but a physical APK build/install remains a manual step.

The browser GPS API already used `/api` when configured correctly. Same-origin `/api` now supports both localhost and the trusted HTTPS network address. Start Trip creates or resumes the signed-in driver's trip for the assigned vehicle. Current Device GPS activates only after the trip source is selected. The phone uses a five-minute, single-use invitation and must sign in as the same driver before exchanging it for a location-only grant. Ending the trip closes ingestion at the server, leaves the final fix visible, and preserves the trip history. Explicit simulation has its own source and is excluded from real trip routes.

SQLite now has `trips.gps_source` and `gps_locations.trip_id`, `driver_id`, and `receiver`. The additive migration was applied after an online backup passed SQLite `quick_check`. It preserved the row counts for trips, locations, incidents, and evidence. The backup is `backend/fleet.db.before-trip-gps-20261208T093446145938Z.bak`. Older GPS positions lack trip links and remain eligible for last-known display without being attributed to a trip retroactively.

The driver can select the laptop webcam, a DroidCam virtual webcam, or another discovered input. A source change goes through Stop and Start so the previous tracks and monitoring session are released. Completing a recording unlocks the Stop control, while an already-started upload can finish from its captured blob. The optional manager MJPEG preview accepts a manager media token and only opens the operator-configured network camera address. Browser-origin incident evidence still comes from the selected driver stream.

Caption changes by page and feature:

- **Login**: removed the sample credentials and repeated sign-in guidance, kept demo controls and errors.
- **Fleet overview and GPS Tracking**: removed the misleading simulated-map subtitle and interval/socket captions. Kept timestamps, driver and vehicle labels, source and connection status, and trip selection.
- **Driver dashboard, trip control, and camera**: removed the welcome description, polling note, duplicate trip/event counts, and camera implementation notes. Camera diagnostics are collapsible in development. Kept the incident-capture notice, permissions, errors, and clip progress.
- **Driver and vehicle details**: removed duplicate incident counts. List filter counts and navigation stayed available.
- **Live Monitoring, Analytics, and Settings**: removed explanatory headers, repeated backend configuration notes, volume descriptions, and filter captions. Kept AI session status, audio test controls, read-only thresholds, and account controls.
- **Incidents and alerts**: shortened the empty-state text. Kept incident evidence status, playback, deletion confirmation, and actionable alert content.

Changed implementation files:

- Backend API and storage: `backend/app/api/deps.py`, `backend/app/api/routes/{gps,trips,monitoring}.py`, `backend/app/models/{gps_location,trip}.py`, `backend/app/schemas/{gps,trip}.py`, `backend/app/db/migrations.py`, `backend/app/services/serializers.py`, `backend/app/gps/simulator.py`, `backend/app/main.py`, `backend/app/core/config.py`, and `backend/app/ai/camera.py`.
- Frontend: `src/hooks/{useTripGeolocation,useFleetSocket}.ts`, `src/services/config.ts`, `src/services/api/{gpsService,tripService}.ts`, `src/types/{gps,trip}.ts`, `src/routes/AppRoutes.tsx`, `src/components/drivers/{DriverLocationControl,DriverCameraPanel}.tsx`, `src/components/map/{FleetMap,VehicleMarker}.tsx`, `src/components/monitoring/DriverMonitorCard.tsx`, and the affected pages above, including the new `src/pages/MobileGpsPage.tsx`.
- Development configuration and tests: `vite.config.ts`, `package.json`, `.env.example`, `backend/.env.example`, and `backend/tests/{test_gps_live,test_api_endpoints,test_camera_source_switch,test_safety_engine}.py`. Escalation-only tests no longer start evidence workers, which could outlive their test and affect the storage quota checks.

See the [Windows and phone setup](PROJECT_CONTEXT.md#run-on-windows-and-share-phone-gps) for trusted HTTPS and the [camera checklist](PROJECT_CONTEXT.md#camera-options-and-simultaneous-use) for hardware verification.

## Real-camera recording follow-up

The two latest live incidents in the project SQLite file were created 4.30 seconds apart for the same driver. The drowsiness incident `869e9abe-d249-4c79-9546-e56f98f13400` has a readable 1,412,785-byte MP4 matching both the stored size and SHA-256. It reports 45.84 seconds. The phone-use incident `82c38c81-c551-4f53-8a3d-bc1583f261c3` has no evidence row. The old recorder returned silently for any incident received during the first clip's ten-second capture or subsequent upload. This explains the missing row in that timing window. There were no stage logs from the original camera run.

The driver frame response supplies the incident ID. Browser MediaRecorder owns capture for that route. Separate capture windows now share the same rolling stream and each flushes and uploads independently. The browser retains additional decoding context around the start of the clip, and FFmpeg trims the earlier frames before encoding H.264. Browser-origin incidents now identify the driver recording source, so the manager camera preview cannot submit a competing clip for them. The backend validates the MP4 before linking it and notifying the manager. Existing SQLite rows and evidence media were preserved.

In isolated Chromium driver and manager sessions, the browser's test camera supplied the stream and deterministic detector responses created two incidents four seconds apart. The real application recorder produced nonzero WebM blobs for both incidents. Both POSTs returned 201, the backend created roughly 15.3-second MP4s with matching SQLite links and file sizes, and the manager played, sought, and downloaded the second clip. Physical webcam and genuine detector inference remain manual verification steps.

The changes are in `src/hooks/useIncidentRecorder.ts`, `src/components/drivers/DriverCameraPanel.tsx`, `src/services/api/evidenceService.ts`, `src/components/incidents/IncidentDetailPanel.tsx`, `src/components/monitoring/DriverMonitorCard.tsx`, `src/pages/MonitoringPage.tsx`, `src/utils/evidenceTrace.ts`, `backend/app/api/routes/monitoring.py`, `backend/app/api/routes/evidence.py`, `backend/app/core/config.py`, `backend/app/main.py`, `backend/app/services/evidence_trace.py`, `backend/app/services/video_service.py`, `backend/.env.example`, `backend/tests/test_evidence_api.py`, and `backend/tests/test_video_conversion.py`. The [real-camera checklist](PROJECT_CONTEXT.md#verify-one-real-camera-incident) describes how to match the diagnostic stages by incident ID.

## Confirmed failure

On 8 December 2026, the three incident-linked evidence rows marked available returned HTTP 200 for metadata and HTTP 404 for authenticated video streaming. Their stored references start with `data/evidence/` and are relative. The previous resolver joined those references to an evidence root that already ended with `data/evidence`. Browser uploads saved absolute paths and the server recorder could save backend-relative paths with the storage directory included.

The configured directory was writable and contained only `.gitkeep`. No transferred MP4 or WebM was found in the project. The three available rows match the metadata-only fixture in `tests/test_phase1_foundation.py`, including the incident description, generated filename, declared 3 MiB size, protection setting, and absence of a hash. That test creates evidence metadata without writing a clip. Manager query-token authentication succeeded. Driver and anonymous access remain restricted.

The driver frame submission loop held the recorder callback from before camera startup. As a result, a successful inference response could create an incident while the retained callback rejected its recording. The loop now calls the current recorder for the active stream. Upload and recording errors stay visible independently of successful inference frames.

## SQLite inspection and backup

The SQLite online backup completed and passed `quick_check`. The backup is `backend/fleet.db.before-evidence-repair-20261208T084156897216Z.bak`.

- Evidence rows inspected: 8
- Rows with a valid, present video: 0
- Unresolvable paths found: 9 (8 video references and 1 snapshot reference)
- Absolute paths found: 0
- Paths rewritten: 0
- Physically absent referenced videos: 8
- Unresolved rows: 8
- Incidents without an evidence association: 11

The metadata-only records reference these filenames. The fixture creates no corresponding MP4s, so they should only be restored if independently verified source recordings actually exist:

- `96c0e7f9-1d04-4dbc-9eb4-9f2223350857_event.mp4`
- `f3cf645b-b796-4787-8e90-95159d15379d_event.mp4`
- `c2344900-fb85-4e57-a4b4-5a6852ba86b3_event.mp4`

The existing expired row is the only historical row with a recorded SHA-256. It references `videos/inc_fd017477_20261027_121337.mp4` and `snapshots/snap_fd017477_20261027_121337.jpg`. Ask for those files only if there is a separate archive and the historical recording is needed. Restoring a file does not change the row's expired status.

Four pending orphan rows reference `videos/inc_d322ac30_20261208_081927.mp4`, `videos/inc_db0ffe41_20261208_081927.mp4`, `videos/inc_b00804e3_20261208_081927.mp4`, and `videos/inc_93b33a26_20261208_081927.mp4`. Their parents are missing from incidents, drivers, vehicles, and safety events, accounting for all 16 foreign-key violations. No correct parent could be established. The three available rows still had their incident links, so the orphan rows are separate from the reproduced playback failure. The legacy SQLite schema also lacks the ORM foreign keys on `drivers.user_id` and `incidents.trip_id`.

## Verification

### DroidCam active-trip streaming (2026-12-08)

The prior implementation opened two competing paths: trip startup selected the
backend network camera, then `DriverCameraPanel` started an authenticated browser
camera session that paused the backend capture and attempted a second DroidCam
virtual-webcam connection. DroidCam mode now uses one backend `CameraManager`
session and an authenticated single-frame preview endpoint. Webcam mode remains
browser-based. The backend logs the first valid frame and existing diagnostics
report frame count, dimensions, actual FPS, reconnects, and read failures.

### Driver login responsiveness (2026-12-08)

The login path previously used a direct `fetch()` with no abort timeout. When
the local frontend/backend or Tailscale proxy was unavailable, the browser
could remain pending and leave the button at `Signing in…`. Authentication now
has a 10-second bounded request, explicit backend/proxy timeout messaging, and
session-restoration errors are surfaced instead of silently hanging. Camera
workers run outside the FastAPI event loop and are not part of login.

Runtime reproduction on an isolated Uvicorn instance showed the first
DroidCam source-selection request synchronously spent about 4.7 seconds inside
detector/model initialization. The concurrent login/health stall risk was the
actual blocking defect. Trip startup, source selection, and DroidCam cleanup
now run through `run_in_threadpool`; a concurrent authentication request stays
responsive while camera initialization proceeds.

The transferred SQLite database was inspected without modification: it contains
an active `DRV-001` DroidCam trip with no persisted endpoint, plus another
historical active trip. The new migration adds nullable camera endpoint fields;
the existing active DroidCam trip is recovered from the configured trusted
stream URL rather than deleting or rewriting historical trip data.

The standard Windows launcher now runs one stable Uvicorn process. Hot reload is
opt-in with `FLEETGUARD_RELOAD=1`; runtime diagnosis showed the Windows reload
child could fail with `WinError 2` and leave the configured port unusable.

### Live Driving Signals synchronization (2026-12-08)

The driver dashboard's DroidCam preview was receiving frames from
`GET /api/monitoring/my-camera-preview`, but its Live Driving Signals poll used
`GET /api/monitoring/my-status`. That endpoint previously recognized only an
active browser camera session; an active DroidCam trip therefore fell through
to the honest no-signal payload (`source=none`, `cameraStatus=stopped`) even
when the shared backend detector was live. The endpoint now checks the
authenticated driver's active DroidCam trip and delegates to the shared live
detector status. No signal values or AI thresholds are fabricated or changed,
and Webcam/browser-session behavior remains unchanged.

### Backend event-loop hang prevention (2026-12-08)

The confirmed hang mechanism was the WebSocket broadcast task calling live
detector initialization, MediaPipe/YOLO inference, and camera status methods
synchronously on FastAPI's asyncio event loop. A connected manager WebSocket
could leave port 8000 listening while `/openapi.json`, health, login, GPS, and
trip requests waited behind camera/model work. Those operations now run in
Starlette's worker threadpool, detector construction is serialized to prevent
duplicate sessions, and the pure-Python MJPEG reader has an explicit socket
timeout plus re-entrant cleanup locking. An unreachable DroidCam can now
degrade to reconnecting/error without blocking unrelated API traffic.

`start_backend.bat` and `start_remote_fleetguard.bat` first probe
`/openapi.json`; a healthy FleetGuard process is reused. An occupied but
unresponsive port is reported with its PID and is never terminated
automatically. `recover_backend.bat` provides an explicit STOP confirmation
before terminating that identified process.

### Strict camera ownership (2026-12-09)

Runtime inspection found no FleetGuard TCP connection to the configured
`100.109.237.97:4747` endpoint while no DroidCam trip was active. The apparent
phone-camera activation is therefore DroidCam's own local app preview, not a
FleetGuard connection. The manager diagnostics gate now permits detector
initialization only for an active `camera_mode=droidcam` trip or an
authenticated browser camera session; stale trips without a camera mode are
ignored.

The driver panel no longer exposes a competing Start AI monitoring/Stop camera
control. Trip start is the normal owner of camera startup; only Retry camera
is available after a genuine failure during an active trip.

### Webcam/DroidCam inference parity (2026-12-09)

Both modes already share MediaPipe landmark extraction, `FrameFeatures`, the
same EAR/MAR/head-pose calculations, `LiveMonitoringPipeline`, thresholds,
temporal durations, safety-engine escalation, audio-warning inputs, and
evidence triggers. The meaningful mismatch was in phone inference: browser
Webcam frames used synchronous YOLO inference on the current frame, while the
server DroidCam path used an asynchronous latest-result slot. Variable network
latency could therefore associate a prior frame's phone result with the current
face frame. DroidCam now runs the same synchronous YOLO call on its current
captured frame. Temporal rules use a monotonic timestamp in both paths.

Live status now reports frame width/height, incoming FPS, frame age, and full
phone-detector diagnostics, and the driver diagnostics panel displays those
values. No detection thresholds or filtering rules were changed.

### DroidCam warning and incident regression (2026-12-09)

The manager `DriverMonitorCard` could keep the global continuous buzzer alive
from a stale warning/critical status, even after frames stopped or the driver
recovered. Alarm activation now requires a fresh status (maximum three seconds),
an actually live camera source, and an active camera state. Driver dashboard
alarms use the same freshness guard; camera disconnects and trip shutdowns
therefore clear behavior-specific alarms.

The backend broadcast loop previously skipped AI processing whenever no manager
WebSocket was connected. A DroidCam trip could consequently produce preview and
status data but no safety event, incident, or evidence. AI processing now runs
for active camera sessions independently of WebSocket subscribers; broadcasts
remain optional notifications. The existing safety-engine cooldown, SQLite
commit, WebSocket payloads, and evidence recorder are unchanged.

### Backend outage diagnostics (2026-12-09)

The observed Vite `ECONNREFUSED` and WebSocket `ECONNABORTED` messages are
downstream consequences of the backend listener disappearing or being restarted;
they are not evidence that Vite itself crashed. Process inspection also found
an orphaned venv Uvicorn alongside the system-Python listener, which can cause
port conflicts during development. Backend startup/shutdown, asyncio
exceptions, and camera/AI errors now persist to `backend/data/fleetguard.log`;
Python faulthandler thread dumps persist to
`backend/data/fleetguard-faulthandler.log`. The health-aware launcher reuses a
healthy listener and refuses to terminate an unhealthy/unknown process.

Final host-level diagnosis found PID 12540, a stale system-Python Uvicorn
process running `app.main:app --host 127.0.0.1 --port 8000`. It was stopped
after command-line verification, then the project launcher started the current
backend successfully. Port 8000 returned OpenAPI HTTP 200 and health HTTP 200.

The backend suite ran 126 tests in isolation. It passed 125 and skipped the opt-in live camera-source test. The frontend production build passed and lint exited successfully with 14 warnings.

The isolated SQLite suite exercises legacy relative paths, SHA-256-verified old Windows paths, duplicate names, unsafe references, missing files, uploads, range responses, retention, and recording from generated frames. A real Uvicorn run verified an incident with no evidence, a driver-authorized test WebM upload, the manager's evidence completion WebSocket event, a CORS preflight, HTTP 401/403 for denied requests, a manager HTTP 206 stream, and an HTTP 200 download. A second Uvicorn process used a relocated SQLite backup and media tree and served identical video bytes, the snapshot, and a matching hash.

Physical webcam capture and the browser's playback and seek controls still need a manual check. In separate driver and manager sessions, start the driver camera and keep it active through a qualifying incident and the ten-second post-event capture. Open the incident before capture finishes. Confirm it changes from processing to playable, then seek and download the clip.

## Changed files

- Storage, repair and persistence: `backend/app/services/storage/local.py`, `backend/app/services/storage/__init__.py`, `backend/app/db/repair_evidence_paths.py`, `backend/app/models/evidence.py`.
- Encoding and media API: `backend/app/services/incident_recorder.py`, `backend/app/services/video_service.py`, `backend/app/api/routes/evidence.py`.
- Driver capture and manager review: `src/components/drivers/DriverCameraPanel.tsx`, `src/hooks/useIncidentRecorder.ts`, `src/pages/IncidentsPage.tsx`, `src/components/incidents/IncidentDetailPanel.tsx`, `src/services/api/evidenceService.ts`, `src/services/api/client.ts`.
- Configuration: `.env.example`, `backend/.env.example`, `src/services/config.ts`.
- Tests: `backend/tests/test_evidence_paths.py`, `backend/tests/test_evidence_api.py`, `backend/tests/test_incident_recorder.py`.
- Project documentation: `PROJECT_CONTEXT.md`, `PROJECT_AUDIT.md`, `PROJECT_STATUS_REPORT.md`.

## DroidCam persistence and logout fix (December 2026)

The incident-loss root cause was in server live-monitor dispatch, not SQLite
or the safety engine. `backend/app/main.py` selected live inference targets
with `driver.code == "DRV-001"`, while `LiveVisionDetector` also discarded
every other driver code and always updated the `DRV-001` temporal tracker. A
valid DroidCam stream could therefore produce preview/status data but never
reach `process_detection` for another authorized active-trip owner. Dispatch
now resolves the active DroidCam trip and passes its persisted driver code
through inference, safety events, incidents, alerts, and evidence scheduling.

The logout-loss root cause was lifecycle coupling in the browser UI: the
driver page unmounted subscriptions/resources, while the manager card could
auto-select a local camera and call `select-source`, overwriting the shared
server camera. DroidCam is now backend-owned for the active trip. Driver
logout leaves the trip and camera worker intact, with an explicit confirmation
notice. Manager live cards do not auto-open or switch a camera when status is
server-live and do not start a second browser evidence recorder. End Trip is
the explicit lifetime boundary that completes the trip and stops the camera.

The existing backend incident recorder uses the shared rolling frame buffer,
portable evidence keys, SQLite metadata, physical MP4 validation, and manager
notifications. No fake events or AI threshold changes were introduced. A
physical phone logout/close-tab/end-trip run still requires the configured
DroidCam device and remains a manual verification step.
## Centralized session and alert audit (December 2026)

The shared backend detector now exposes session metadata and an authenticated
manager JPEG preview for active DroidCam trips, removing manager-side source
takeover and duplicate browser evidence recording. Manager views are silent;
Android polls a grant-scoped alert endpoint for driver-only warnings. Backend
tests passed 133 tests with one skip, frontend lint exited successfully with
existing warnings, and the production build passed. Physical DroidCam, Android
audio, and browser visual smoke testing remain deployment checks.
## Mobile GPS and DroidCam evidence audit (December 2026)

The confirmed mobile GPS defect was a request/response field mismatch in the
Android service: it sent `lat`/`lng`/`accuracyM`/`speedKmh`, while the strict
backend schema accepts `latitude`/`longitude`/`accuracy`/`speed`. Android now
sends the accepted contract and preserves metres-per-second speed units.
Live status lookup no longer rejects non-seed driver IDs, and incidents use
the latest live trip GPS coordinates when available.

DroidCam evidence already uses the backend camera's shared rolling frame
buffer through the common incident recorder; no second camera connection or
Webcam substitution is introduced. Automated recorder tests pass, but a real
phone trip is still required to verify the physical DroidCam MP4, playback,
and post-event timing on the deployed device.
## Live GPS configuration verification (December 2026)

The local backend configuration was changed from `GPS_MODE=simulation` to
`GPS_MODE=live`. The previous listener was an older Uvicorn process that had
already loaded simulation mode; it was identified by its FleetGuard Uvicorn
command line, stopped, and restarted through `start_backend.bat`. Startup then
reported `AI_MODE=live GPS_MODE=live`, and `/api/health` returned HTTP 200.

After restart, no newer simulation rows were generated. Existing simulation
history was preserved. The database contains older live `receiver=device`
records for Webcam trips, but no current mobile (`receiver=mobile`) record;
physical Android pairing and movement are still required to produce that
runtime evidence.
## Ongoing-trip visibility audit (December 2026)

The manager GPS page previously built its map/list entirely from location
records. An in-progress trip with no accepted GPS fix was therefore invisible,
even though `/api/trips` returned it. The page now renders active trips from
the trip response independently and labels them Waiting for GPS until a genuine
location arrives; WebSocket GPS updates still replace the vehicle snapshot
without a page reload.

The Android grant is trip-scoped and independent of browser logout. The current
source sends the strict mobile GPS payload, but no `receiver=mobile` row exists
in this database, indicating that the installed phone APK has not completed a
successful pairing/update run. Rebuild/install the Android companion before
physical mobile verification.
## GPS map destination and route audit (December 2026)

The GPS page now selects the first ongoing trip automatically, so its stored
destination is passed to the map even before a location fix exists. The Leaflet
map fits the selected genuine location and destination when both are available,
or centers on the destination alone. Vehicle markers continue to update from
WebSocket snapshots without rebuilding or reloading the page. No route or
coordinate is fabricated when either endpoint is unavailable.
## GPS map destination fallback audit (December 2026)

The active DroidCam trip currently has `gps_source=mobile`, but SQLite still
contains no `receiver=mobile` location and its destination coordinates are
NULL. The Tailscale HTTPS origin is reachable (the health HEAD request returned
HTTP 405, proving the host/API is responding; `/api/health` GET returns 200).

The GPS page now resolves an active trip's existing destination address through
the supported Nominatim geocoder when coordinates were not persisted, while
still preferring stored coordinates. It displays the destination without GPS,
requests an OSRM road route only when a genuine current fix exists, and keeps
live marker updates incremental. No coordinates are fabricated or persisted by
the fallback.
## Navigation and traffic audit (December 2026)

The existing OSRM route is now requested with road geometry, route distance,
duration, alternatives, and maneuver steps. Rerouting is throttled to one
request per 10 seconds and is disabled for stale/disconnected fixes. The map
draws the planned route in blue and the UI reports ordinary OSRM ETA separately
from live traffic. Traffic is explicitly unavailable until an operator supplies
the server-side `TOMTOM_API_KEY`; no random congestion or traffic-aware ETA is
shown. TomTom's official SDK documentation describes live traffic as provider-
dependent and its traffic APIs/SDK components as preview in the referenced
versions, so no paid service or key was enabled in this change.
