import hashlib
import math
import secrets
import time
import json
import urllib.parse
import urllib.request
from typing import Literal
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.api.deps import get_current_driver, get_current_user, get_db, require_fleet_admin
from app.core.config import settings
from app.gps.simulator import record_position
from app.models import Driver, GPSLocation, Trip, User, Vehicle
from app.schemas.gps import DriverGPSUpdateIn
from app.services.serializers import gps_to_dict, trip_to_dict
from app.websocket.manager import manager

router = APIRouter()


class GPSUpdateCompat(BaseModel):
    """Payload shape used by the second ZIP's driver GPS uploader."""
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    speedKmh: float = Field(default=0, ge=0, le=250)
    heading: float = Field(default=0, ge=0, le=360)
    accuracyM: float = Field(default=100, gt=0, le=10000)
    timestamp: datetime | None = None

# Vehicles with no live signal in the seed data (mirrors the frontend mock:
# offline vehicles report no position).
_NO_SIGNAL_STATUSES = {"offline"}


@router.get("/config")
def gps_driver_config(_driver: Driver = Depends(get_current_driver)):
    """Return update policy to a signed-in driver without requesting location permission."""
    return {
        "updateIntervalSeconds": settings.gps_update_interval_seconds,
        "minimumIntervalSeconds": settings.gps_min_server_interval_seconds,
        "minMovementMeters": settings.gps_min_update_distance_meters,
        "staleAfterSeconds": settings.gps_stale_after_seconds,
        "maxAccuracyMeters": settings.gps_max_accuracy_meters,
    }


def _trackable_vehicles(db: Session) -> list[Vehicle]:
    return [v for v in db.query(Vehicle).all() if v.status not in _NO_SIGNAL_STATUSES]


def _latest_location(db: Session, vehicle: Vehicle, source: str | None = None) -> GPSLocation | None:
    query = db.query(GPSLocation).filter(GPSLocation.vehicle_id == vehicle.id)
    if source:
        query = query.filter(GPSLocation.source == source)
    return query.order_by(GPSLocation.timestamp.desc()).first()


def _visible_location(db: Session, vehicle: Vehicle) -> GPSLocation | None:
    active = db.query(Trip).filter(Trip.vehicle_id == vehicle.id, Trip.status == "in-progress").first()
    if active:
        current = db.query(GPSLocation).filter(GPSLocation.trip_id == active.id).order_by(GPSLocation.timestamp.desc()).first()
        if current and (active.gps_source == "simulation" or current.source == "live"):
            return current
        return _latest_location(db, vehicle, "live")
    latest = db.query(GPSLocation).filter(GPSLocation.vehicle_id == vehicle.id,
        (GPSLocation.trip_id.isnot(None)) | (GPSLocation.source == "live")
    ).order_by(GPSLocation.timestamp.desc()).first()
    if latest:
        return latest
    if settings.gps_mode.strip().lower() == "simulation":
        return record_position(db, vehicle)
    return None


def _distance_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius_m = 6_371_000
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi, d_lam = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lam / 2) ** 2
    return 2 * radius_m * math.asin(math.sqrt(min(1.0, a)))


class SourceSelection(BaseModel):
    source: Literal["device", "mobile", "simulation"] | None


class PairClaim(BaseModel):
    code: str = Field(min_length=32, max_length=128)


# Pairings are process-local and intentionally revoked by a backend restart.
# Only hashes are retained. The phone grant is scoped to one trip.
_pairs: dict[str, tuple[str, float]] = {}
_grants: dict[str, tuple[str, float]] = {}


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def _owned_trip(db: Session, driver: Driver, trip_id: str | None = None) -> Trip:
    if not driver.assigned_vehicle_id:
        raise HTTPException(409, "No vehicle is assigned to this driver")
    q = db.query(Trip).filter(Trip.driver_id == driver.id, Trip.vehicle_id == driver.assigned_vehicle_id,
                              Trip.status == "in-progress")
    if trip_id:
        q = q.filter(Trip.id == trip_id)
    trip = q.order_by(Trip.start_time.desc()).first()
    if not trip:
        raise HTTPException(409, "An active trip for this vehicle is required")
    return trip


def _lock_source(db: Session, trip: Trip, source: str) -> None:
    locked = db.execute(update(Trip).where(
        Trip.id == trip.id, Trip.status == "in-progress", Trip.gps_source == source,
    ).values(gps_source=source))
    if not locked.rowcount:
        raise HTTPException(409, "GPS source or trip has changed")


def _revoke(trip_id: str) -> None:
    _pairs.pop(trip_id, None)
    _grants.pop(trip_id, None)


@router.put("/trips/{trip_id}/source")
async def select_trip_source(trip_id: str, payload: SourceSelection, db: Session = Depends(get_db),
                             driver: Driver = Depends(get_current_driver)):
    trip = _owned_trip(db, driver, trip_id)
    changed = db.execute(update(Trip).where(Trip.id == trip.id, Trip.status == "in-progress")
                         .values(gps_source=payload.source))
    if not changed.rowcount:
        raise HTTPException(409, "Trip has ended")
    _revoke(trip.id)
    db.commit()
    await manager.broadcast("trip_update", trip_to_dict(trip, driver, trip.vehicle))
    return {"source": payload.source}


@router.post("/trips/{trip_id}/pair")
async def issue_pair(trip_id: str, response: Response, db: Session = Depends(get_db),
                     driver: Driver = Depends(get_current_driver)):
    trip = _owned_trip(db, driver, trip_id)
    _lock_source(db, trip, "mobile")
    now = time.monotonic()
    for entries in (_pairs, _grants):
        for key, (_, expiry) in list(entries.items()):
            if expiry <= now:
                del entries[key]
    _revoke(trip.id)
    code = secrets.token_urlsafe(32)
    _pairs[trip.id] = (_hash(code), now + 300)
    db.commit()
    response.headers["Cache-Control"] = "no-store"
    return {"code": code, "expiresInSeconds": 300}


def _find_scope(entries: dict[str, tuple[str, float]], token: str | None) -> str:
    if token and len(token) <= 128:
        digest = _hash(token)
        for trip_id, (expected, expiry) in entries.items():
            if expiry > time.monotonic() and secrets.compare_digest(expected, digest):
                return trip_id
    raise HTTPException(401, "GPS connection has expired or was disconnected")


def _mobile_trip(db: Session, trip_id: str) -> Trip:
    trip = db.get(Trip, trip_id)
    if not trip or trip.status != "in-progress" or trip.gps_source != "mobile":
        raise HTTPException(409, "Mobile GPS tracking has stopped")
    driver = trip.driver
    user = db.get(User, driver.user_id) if driver and driver.user_id else None
    if not user or not user.is_active or user.role != "driver" or driver.assigned_vehicle_id != trip.vehicle_id:
        raise HTTPException(403, "This trip is no longer authorized for mobile GPS")
    return trip


@router.post("/mobile/claim")
async def claim_pair(payload: PairClaim, response: Response, db: Session = Depends(get_db),
                     driver: Driver = Depends(get_current_driver)):
    trip_id = _find_scope(_pairs, payload.code)
    _owned_trip(db, driver, trip_id)
    return await _claim_mobile_grant(trip_id, response, db)


async def _claim_mobile_grant(trip_id: str, response: Response, db: Session):
    trip = _mobile_trip(db, trip_id)
    _lock_source(db, trip, "mobile")
    del _pairs[trip.id]
    grant = secrets.token_urlsafe(32)
    _grants[trip.id] = (_hash(grant), time.monotonic() + 12 * 3600)
    db.commit()
    response.headers["Cache-Control"] = "no-store"
    return {"grant": grant, "config": gps_driver_config(trip.driver)}


@router.post("/mobile/native-claim")
async def claim_native_pair(payload: PairClaim, response: Response, db: Session = Depends(get_db)):
    """Claim a one-time pairing code from the native GPS companion.

    The code is generated only for the driver's active mobile-source trip,
    expires after five minutes, and is replaced by a trip-scoped grant.
    No reusable account credential is placed on the phone or in its link.
    """
    trip_id = _find_scope(_pairs, payload.code)
    return await _claim_mobile_grant(trip_id, response, db)


@router.get("/mobile/status")
async def mobile_status(db: Session = Depends(get_db), x_gps_grant: str | None = Header(None)):
    trip = _mobile_trip(db, _find_scope(_grants, x_gps_grant))
    return {"connected": True, "config": gps_driver_config(trip.driver)}


@router.get("/mobile/alerts")
def mobile_alerts(db: Session = Depends(get_db), x_gps_grant: str | None = Header(None)):
    """Return the authoritative current warning state to the paired device."""
    trip = _mobile_trip(db, _find_scope(_grants, x_gps_grant))
    from app.ai.factory import get_driver_status

    status = get_driver_status(trip.driver.code, trip.vehicle.code)
    now = datetime.now(timezone.utc)
    status_time = status.get("frameTimestamp") or status.get("lastUpdated")
    fresh = False
    if status_time:
        try:
            parsed = datetime.fromisoformat(str(status_time).replace("Z", "+00:00"))
            fresh = (now - parsed).total_seconds() <= 3.0
        except ValueError:
            pass
    reason = None
    for candidate, fields in (
        ("drowsiness", ("drowsinessLevel", "eyeState")),
        ("phone_use", ("phoneUseStatus",)),
        ("distraction", ("distractionStatus",)),
    ):
        if any(status.get(field) in {"warning", "critical"} for field in fields):
            reason = candidate
            break
    active = bool(fresh and reason and status.get("source") in {"live", "browser_live"})
    revision = status_time or now.isoformat()
    return {
        "active": active,
        "reason": reason if active else None,
        "alertId": f"{trip.id}:{revision}:{reason or 'clear'}",
        "tripId": trip.id,
        "driverId": trip.driver.code,
        "timestamp": status_time or now.isoformat(),
        "source": status.get("source", "none"),
    }


@router.delete("/mobile")
async def disconnect_mobile(db: Session = Depends(get_db), x_gps_grant: str | None = Header(None)):
    trip = _mobile_trip(db, _find_scope(_grants, x_gps_grant))
    _lock_source(db, trip, "mobile")
    trip.gps_source = None
    _revoke(trip.id)
    db.commit()
    await manager.broadcast("trip_update", trip_to_dict(trip, trip.driver, trip.vehicle))
    return {"connected": False}


@router.post("/my-location")
async def gps_update_my_location(
    payload: DriverGPSUpdateIn,
    db: Session = Depends(get_db),
    driver: Driver = Depends(get_current_driver),
    trip_id: str | None = None,
):
    trip = _owned_trip(db, driver, trip_id)
    return await _save_location(payload, db, trip, "device")


@router.post("/mobile/location")
async def gps_update_mobile(payload: DriverGPSUpdateIn, db: Session = Depends(get_db),
                            x_gps_grant: str | None = Header(None)):
    trip = _mobile_trip(db, _find_scope(_grants, x_gps_grant))
    return await _save_location(payload, db, trip, "mobile")


@router.post("/trips/{trip_id}/simulate")
async def simulate_trip(trip_id: str, db: Session = Depends(get_db), driver: Driver = Depends(get_current_driver)):
    trip = _owned_trip(db, driver, trip_id)
    _lock_source(db, trip, "simulation")
    loc = record_position(db, trip.vehicle, trip)
    event = gps_to_dict(loc, trip.vehicle.code)
    await manager.broadcast("gps_update", event)
    return {"accepted": True, "location": event}


@router.get("/trips/{trip_id}/route")
def trip_route(trip_id: str, db: Session = Depends(get_db), _admin: User = Depends(require_fleet_admin)):
    trip = db.get(Trip, trip_id)
    if not trip:
        raise HTTPException(404, "Trip not found")
    points = db.query(GPSLocation).filter(GPSLocation.trip_id == trip.id, GPSLocation.source == "live").order_by(
        GPSLocation.timestamp.asc()
    ).all()
    return [gps_to_dict(point, trip.vehicle.code) for point in points]


async def _save_location(payload: DriverGPSUpdateIn, db: Session, trip: Trip, source: str):
    _lock_source(db, trip, source)
    vehicle, driver = trip.vehicle, trip.driver
    if payload.accuracy > settings.gps_max_accuracy_meters:
        raise HTTPException(status_code=422, detail="GPS accuracy exceeds the configured maximum")

    now = datetime.now(timezone.utc)
    client_timestamp = payload.timestamp.astimezone(timezone.utc)
    trip_start = trip.start_time if trip.start_time.tzinfo else trip.start_time.replace(tzinfo=timezone.utc)
    if client_timestamp < max(trip_start, now - timedelta(minutes=2)) or client_timestamp > now + timedelta(seconds=5):
        raise HTTPException(status_code=422, detail="GPS timestamp is outside the allowed time window")

    previous = _latest_location(db, vehicle, source="live")
    if previous:
        previous_ts = previous.timestamp if previous.timestamp.tzinfo else previous.timestamp.replace(tzinfo=timezone.utc)
        if client_timestamp <= previous_ts:
            raise HTTPException(status_code=422, detail="GPS timestamp must be newer than the last accepted update")
        age = (now - previous_ts).total_seconds()
        moved = _distance_meters(previous.latitude, previous.longitude, payload.latitude, payload.longitude)
        if age < settings.gps_min_server_interval_seconds:
            return {"accepted": False, "reason": "minimum update interval", "retryAfterSeconds": round(settings.gps_min_server_interval_seconds - age, 2)}
        uncertainty_distance = max(previous.accuracy_m or 0.0, payload.accuracy)
        movement_threshold = max(settings.gps_min_update_distance_meters, uncertainty_distance)
        if age < settings.gps_update_interval_seconds and moved < movement_threshold:
            return {"accepted": False, "reason": "below movement threshold", "retryAfterSeconds": round(settings.gps_update_interval_seconds - age, 2)}

    location = GPSLocation(
        vehicle_id=vehicle.id,
        driver_id=driver.id,
        trip_id=trip.id,
        receiver=source,
        latitude=payload.latitude,
        longitude=payload.longitude,
        accuracy_m=payload.accuracy,
        speed_kmh=round(payload.speed * 3.6, 2) if payload.speed is not None else 0.0,
        heading=payload.heading if payload.heading is not None else 0.0,
        reported_speed_kmh=round(payload.speed * 3.6, 2) if payload.speed is not None else None,
        reported_heading=payload.heading,
        acceleration_ms2=0.0,
        source="live",
        timestamp=client_timestamp,
    )
    db.add(location)
    db.commit()
    db.refresh(location)

    event = gps_to_dict(location, vehicle.code, driver.code)
    await manager.broadcast("gps_update", event)
    return {"accepted": True, "location": event}


@router.get("/my-vehicle")
def gps_my_vehicle(
    db: Session = Depends(get_db),
    driver: Driver = Depends(get_current_driver),
):
    """Current position for the authenticated driver's assigned vehicle only."""
    if not driver.assigned_vehicle_id:
        raise HTTPException(status_code=404, detail="No vehicle is assigned to this driver")
    vehicle = db.query(Vehicle).filter(Vehicle.id == driver.assigned_vehicle_id).first()
    if not vehicle:
        raise HTTPException(status_code=404, detail="Assigned vehicle was not found")
    if vehicle.status in _NO_SIGNAL_STATUSES:
        raise HTTPException(status_code=404, detail="Assigned vehicle has no live GPS signal")
    loc = _visible_location(db, vehicle)
    if not loc:
        raise HTTPException(status_code=404, detail="No GPS position is available")
    return gps_to_dict(loc, vehicle.code, driver.code if loc.source == "live" else None)


@router.get("/vehicles")
def gps_all_vehicles(db: Session = Depends(get_db), _admin: User = Depends(require_fleet_admin)):
    """Current live position when available, else labeled simulation per GPS_MODE."""
    result = []
    for vehicle in _trackable_vehicles(db):
        loc = _visible_location(db, vehicle)
        if loc:
            assigned_driver = vehicle.assigned_driver.code if vehicle.assigned_driver else None
            result.append(gps_to_dict(loc, vehicle.code, assigned_driver if loc.source == "live" else None))
    return result


@router.get("/traffic-route")
def traffic_route(
    originLat: float = Query(..., ge=-90, le=90), originLng: float = Query(..., ge=-180, le=180),
    destinationLat: float = Query(..., ge=-90, le=90), destinationLng: float = Query(..., ge=-180, le=180),
    _user: User = Depends(get_current_user),
):
    """Server-side TomTom traffic-aware route proxy.

    The key never reaches the browser. With no configured key, callers receive
    an explicit unavailable response and continue using the public OSRM route.
    """
    if not settings.tomtom_api_key.strip():
        return {"available": False, "message": "Traffic information unavailable"}
    coords = f"{originLat},{originLng}:{destinationLat},{destinationLng}"
    query = urllib.parse.urlencode({"traffic": "true", "travelMode": "car", "key": settings.tomtom_api_key.strip()})
    url = f"https://api.tomtom.com/routing/1/calculateRoute/{coords}/json?{query}"
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            payload = json.loads(response.read().decode("utf-8"))
        route = (payload.get("routes") or [{}])[0]
        summary = route.get("summary") or {}
        return {
            "available": True,
            "delaySeconds": summary.get("trafficDelayInSeconds"),
            "trafficLengthMeters": summary.get("trafficLengthInMeters"),
            "travelTimeSeconds": summary.get("travelTimeInSeconds"),
            "noTrafficTravelTimeSeconds": summary.get("noTrafficTravelTimeInSeconds"),
            "provider": "tomtom",
        }
    except Exception:
        return {"available": False, "message": "Traffic information unavailable"}


@router.get("/vehicles/{vehicle_code}")
def gps_one_vehicle(vehicle_code: str, db: Session = Depends(get_db), _admin: User = Depends(require_fleet_admin)):
    vehicle = db.query(Vehicle).filter(Vehicle.code == vehicle_code).first()
    if not vehicle:
        raise HTTPException(status_code=404, detail=f"Vehicle '{vehicle_code}' not found")
    if vehicle.status in _NO_SIGNAL_STATUSES:
        raise HTTPException(status_code=404, detail=f"Vehicle '{vehicle_code}' has no live GPS signal")
    loc = _visible_location(db, vehicle)
    if not loc:
        raise HTTPException(status_code=404, detail=f"Vehicle '{vehicle_code}' has no GPS position")
    return gps_to_dict(loc, vehicle.code)


@router.get("/history/{vehicle_code}")
def gps_history(vehicle_code: str, limit: int = Query(50, ge=1, le=1000), db: Session = Depends(get_db), _admin: User = Depends(require_fleet_admin)):
    vehicle = db.query(Vehicle).filter(Vehicle.code == vehicle_code).first()
    if not vehicle:
        raise HTTPException(status_code=404, detail=f"Vehicle '{vehicle_code}' not found")

    rows = (
        db.query(GPSLocation)
        .filter(GPSLocation.vehicle_id == vehicle.id)
        .order_by(GPSLocation.timestamp.desc())
        .limit(limit)
        .all()
    )
    return [gps_to_dict(r, vehicle.code) for r in rows]


@router.get("/locations")
def gps_locations_alias(db: Session = Depends(get_db), _admin: User = Depends(require_fleet_admin)):
    """Alias matching the existing frontend gpsService.getVehicleLocations()
    call path (`/gps/locations`). Same data as GET /gps/vehicles."""
    return gps_all_vehicles(db)


@router.post("/update")
async def gps_update_compat(
    payload: GPSUpdateCompat,
    db: Session = Depends(get_db),
    driver: Driver = Depends(get_current_driver),
):
    """Compatibility endpoint for the GPS payload used in ZIP 2.

    It deliberately reuses /my-location validation so the compatibility path
    cannot bypass assignment checks, accuracy limits, timestamp checks, or
    server-side rate/movement limits.
    """
    normalized = DriverGPSUpdateIn(
        latitude=payload.lat,
        longitude=payload.lng,
        accuracy=payload.accuracyM,
        speed=payload.speedKmh / 3.6,
        heading=payload.heading,
        timestamp=payload.timestamp or datetime.now(timezone.utc),
    )
    return await gps_update_my_location(normalized, db, driver)
