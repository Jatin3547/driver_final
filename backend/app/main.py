"""AI Fleet Management API — application entrypoint.

Endpoints are added by creating a new module under `app/api/routes/` and
registering it inside `app/api/routes/__init__.py`; this file does not
need to change when new domains are added.

On startup this module:
  1. Creates database tables and seeds demo data if the DB is empty
     (app.db.init_db.init_db) — real SQLAlchemy + real SQLite/PostgreSQL.
  2. Starts a background asyncio task that, every 5 seconds while at
     least one WebSocket client is connected:
       - advances the GPS simulation and broadcasts "gps_update"
       - advances the driver-monitoring simulation and broadcasts
         "monitoring_update"
       - runs the active AI detector (simulation by default, or live if
         AI_MODE=live and a camera + optional CV deps are available) for
         a few online drivers, persists SafetyEvents, escalates to
         Incident/Alert via app.services.safety_engine (with cooldown
         deduplication), and broadcasts "safety_event" /
         "incident_created" / "alert_created" accordingly.

Every monitoring broadcast carries its actual source (simulation, server
camera, driver browser camera, or none) so simulated data is never
indistinguishable from real data.
"""

import asyncio
import contextlib
import faulthandler
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool

from app.ai.factory import (
    active_source,
    clear_browser_driver_state,
    get_detector,
    get_driver_status,
    resume_fleet_camera_after_browser_session,
    shutdown_detector,
)
from app.ai.browser_sessions import browser_sessions
from app.api.routes import api_router
from app.core.config import settings
from app.db.init_db import init_db
from app.db.session import SessionLocal
from app.gps.simulator import record_position
from app.models import Driver, GPSLocation, SafetyEvent, Trip, Vehicle
from app.services.evidence_manager import run_retention_cleanup
from app.services.evidence_trace import RedactMediaTokens
from app.services.safety_engine import process_detection
from app.services.serializers import (
    alert_to_dict,
    gps_to_dict,
    incident_to_dict,
    safety_event_to_dict,
    monitoring_session_to_dict,
)
from app.websocket.manager import manager

_LOG_DIR = Path(__file__).resolve().parents[1] / "data"
_LOG_DIR.mkdir(parents=True, exist_ok=True)
_LOG_FILE = _LOG_DIR / "fleetguard.log"
_FAULT_FILE = _LOG_DIR / "fleetguard-faulthandler.log"
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
    handlers=[
        logging.StreamHandler(),
        RotatingFileHandler(_LOG_FILE, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"),
    ],
    force=True,
)
try:
    _fault_handle = _FAULT_FILE.open("a", encoding="utf-8")
    faulthandler.enable(file=_fault_handle, all_threads=True)
except OSError:
    _fault_handle = None
for log_name in ("uvicorn.access", "uvicorn.error"):
    logging.getLogger(log_name).addFilter(RedactMediaTokens())
logger = logging.getLogger("fleet.main")

_ONLINE_STATUSES = {"active", "on-trip"}
_TRACKABLE_STATUSES_EXCLUDE = {"offline"}
_AI_DRIVERS_PER_TICK = 3
_AI_MIN_GAP_SECONDS = 15


async def _broadcast_loop() -> None:
    tick = 0
    while True:
        await asyncio.sleep(0.5)
        tick += 1
        expired_browser_sessions = browser_sessions.expire_idle()
        for _, session in expired_browser_sessions:
            clear_browser_driver_state(session["driverCode"])
        if expired_browser_sessions and not browser_sessions.list_active():
            resume_fleet_camera_after_browser_session()
        db = SessionLocal()
        try:
            # Retention cleanup every ~5 minutes (600 ticks of 0.5s)
            if tick % 600 == 0:
                try:
                    run_retention_cleanup(db)
                except Exception as cleanup_exc:
                    logger.warning("Periodic retention cleanup: %s", cleanup_exc)

            # --- Simulation GPS refresh (5s cadence; never overwrites a live vehicle position) ---
            if tick % 10 == 0 and settings.gps_mode.strip().lower() == "simulation":
                vehicles = [v for v in db.query(Vehicle).all() if v.status not in _TRACKABLE_STATUSES_EXCLUDE]
                for vehicle in vehicles:
                    if db.query(Trip.id).filter(Trip.vehicle_id == vehicle.id, Trip.status == "in-progress").first():
                        continue
                    live_position = (
                        db.query(GPSLocation.id)
                        .filter(GPSLocation.vehicle_id == vehicle.id,
                                (GPSLocation.source == "live") | (GPSLocation.trip_id.isnot(None)))
                        .first()
                    )
                    if live_position:
                        continue
                    loc = record_position(db, vehicle)
                    await manager.broadcast("gps_update", gps_to_dict(loc, vehicle.code))

            # Camera/model initialization and inference are synchronous and can
            # take seconds. Never run them on the asyncio event-loop thread:
            # login, health, GPS, and ordinary REST requests must stay live.
            online_drivers = [
                d for d in db.query(Driver).all() if d.status in _ONLINE_STATUSES and d.assigned_vehicle_id
            ]

            # A live detector owns a physical/network camera. Do not lazily
            # construct it merely because a dashboard WebSocket is connected:
            # camera ownership begins only with an authenticated browser
            # session or an active trip explicitly configured for DroidCam.
            has_browser_camera = bool(browser_sessions.list_active())
            droidcam_trip = db.query(Trip).filter(
                Trip.status == "in-progress", Trip.camera_mode == "droidcam"
            ).order_by(Trip.start_time.desc()).first()
            if not has_browser_camera and droidcam_trip is None:
                continue

            source = await run_in_threadpool(active_source)

            # --- Monitoring status snapshot ---
            if source in {"simulation", "live"}:
                # A server camera status belongs to the persisted active
                # DroidCam trip, not to whichever browser session happens to
                # be connected. This keeps logout/refresh independent.
                status_drivers = (
                    [db.query(Driver).filter(Driver.id == droidcam_trip.driver_id).first()]
                    if droidcam_trip is not None and source == "live"
                    else online_drivers
                )
                for driver in status_drivers:
                    if driver is None:
                        continue
                    vehicle = db.query(Vehicle).filter(Vehicle.id == driver.assigned_vehicle_id).first()
                    if not vehicle:
                        continue
                    status = await run_in_threadpool(get_driver_status, driver.code, vehicle.code)
                    if droidcam_trip is not None and source == "live":
                        status = monitoring_session_to_dict(status, droidcam_trip, driver, vehicle)
                    await manager.broadcast("monitoring_update", status)

            # --- AI detection -> safety event -> incident/alert escalation ---
            detector = await run_in_threadpool(get_detector)
            target_drivers = (
                [db.query(Driver).filter(Driver.id == droidcam_trip.driver_id).first()]
                if source == "live" and droidcam_trip is not None
                else online_drivers[:_AI_DRIVERS_PER_TICK] if source == "simulation" else []
            )
            for driver in target_drivers:
                if driver is None:
                    continue
                recent = (
                    db.query(SafetyEvent)
                    .filter(SafetyEvent.driver_id == driver.id)
                    .order_by(SafetyEvent.timestamp.desc())
                    .first()
                )
                if recent:
                    recent_ts = recent.timestamp if recent.timestamp.tzinfo else recent.timestamp.replace(
                        tzinfo=timezone.utc
                    )
                    if (datetime.now(timezone.utc) - recent_ts).total_seconds() < _AI_MIN_GAP_SECONDS:
                        continue

                vehicle = db.query(Vehicle).filter(Vehicle.id == driver.assigned_vehicle_id).first()
                if not vehicle:
                    continue

                try:
                    detections = await run_in_threadpool(detector.analyze_frame, driver.code)
                except Exception:
                    logger.debug("AI detector unavailable this tick (expected in demo/no-camera mode)")
                    continue

                for detection in detections:
                    result = process_detection(db, driver, vehicle, detection)
                    await manager.broadcast(
                        "safety_event",
                        safety_event_to_dict(result["event"], driver.code, vehicle.code),
                    )
                    if result["incident"] is not None:
                        await manager.broadcast(
                            "incident_created",
                            incident_to_dict(result["incident"], driver, vehicle),
                        )
                    if result["alert"] is not None:
                        await manager.broadcast(
                            "alert_created",
                            alert_to_dict(result["alert"], driver, vehicle),
                        )
        except Exception:
            logger.exception("Broadcast loop tick failed")
        finally:
            db.close()


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    loop = asyncio.get_running_loop()
    def _asyncio_exception_handler(current_loop, context):
        exc = context.get("exception")
        if exc is not None:
            logger.error("Unhandled asyncio exception: %s", context.get("message"), exc_info=(type(exc), exc, exc.__traceback__))
        else:
            logger.error("Unhandled asyncio exception: %s", context.get("message"))
    loop.set_exception_handler(_asyncio_exception_handler)
    logger.info("Initializing database (%s)...", settings.database_url)
    init_db()
    with SessionLocal() as db_cleanup:
        try:
            run_retention_cleanup(db_cleanup)
        except Exception as e:
            logger.warning("Startup retention cleanup: %s", e)

    logger.info("Database ready. AI_MODE=%s GPS_MODE=%s", settings.ai_mode, settings.gps_mode)
    task = asyncio.create_task(_broadcast_loop())
    try:
        yield
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        shutdown_detector()
        logger.info("FleetGuard backend shutdown complete")


app = FastAPI(
    title="AI Fleet Management API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix="/api")
