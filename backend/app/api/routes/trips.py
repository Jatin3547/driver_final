"""Trips endpoints — tracks active and historical fleet trips.

Associates trips with drivers and vehicles, and connects with incidents
that happen during the trip.

Access control
--------------
Fleet managers (fleet_admin/admin/manager): full access to all trips.
Driver-role users: can view only their own trips via GET /my-trips.
                   Cannot list all trips, start trips, or update trips.
"""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from starlette.concurrency import run_in_threadpool
from sqlalchemy import or_, update
from sqlalchemy.orm import Session

from app.api.deps import MANAGER_ROLES, get_current_driver, get_current_user, get_db, require_fleet_admin
from app.models import Driver, Incident, Trip, User, Vehicle
from app.schemas.trip import DriverTripStart, TripCreate, TripOut, TripUpdate
from app.services.serializers import trip_to_dict
from app.websocket.manager import manager
from app.services.camera_network import validate_camera_endpoint

router = APIRouter()


def _activate_droidcam_camera(camera_url: str) -> None:
    """Initialize/switch the live detector off the FastAPI event loop."""
    from app.ai.factory import get_detector
    detector = get_detector()
    camera = getattr(detector, "camera", None)
    if camera is None:
        raise RuntimeError("Live camera monitoring is unavailable")
    if hasattr(camera, "start") and not getattr(camera, "_running", False):
        camera.start()
    camera.switch_source(camera_url)


def _stop_droidcam_camera() -> None:
    from app.ai.factory import get_detector
    camera = getattr(get_detector(), "camera", None)
    if camera is not None:
        camera.stop()


def _build_trip_list(trips, db: Session) -> list:
    driver_map = {d.id: d for d in db.query(Driver).all()}
    vehicle_map = {v.id: v for v in db.query(Vehicle).all()}

    incident_counts: dict[str, int] = {}
    for inc in db.query(Incident).filter(Incident.trip_id.isnot(None)).all():
        if inc.trip_id:
            incident_counts[inc.trip_id] = incident_counts.get(inc.trip_id, 0) + 1

    return [
        trip_to_dict(
            t,
            driver=driver_map.get(t.driver_id),
            vehicle=vehicle_map.get(t.vehicle_id),
            incident_count=incident_counts.get(t.id, 0),
        )
        for t in trips
    ]


@router.get("", response_model=list[TripOut])
def list_trips(
    status_filter: str | None = None,
    driver_code: str | None = None,
    vehicle_code: str | None = None,
    db: Session = Depends(get_db),
    _admin=Depends(require_fleet_admin),
):
    """List all trips — fleet managers only."""
    query = db.query(Trip).order_by(Trip.start_time.desc())

    if status_filter:
        query = query.filter(Trip.status == status_filter)

    if driver_code:
        driver = db.query(Driver).filter(Driver.code == driver_code).first()
        if driver:
            query = query.filter(Trip.driver_id == driver.id)
        else:
            return []

    if vehicle_code:
        vehicle = db.query(Vehicle).filter(Vehicle.code == vehicle_code).first()
        if vehicle:
            query = query.filter(Trip.vehicle_id == vehicle.id)
        else:
            return []

    return _build_trip_list(query.all(), db)


@router.get("/active", response_model=list[TripOut])
def list_active_trips(db: Session = Depends(get_db), _admin=Depends(require_fleet_admin)):
    """Returns currently in-progress trips — fleet managers only."""
    trips = db.query(Trip).filter(Trip.status == "in-progress").order_by(Trip.start_time.desc()).all()
    return _build_trip_list(trips, db)


@router.get("/my-trips", response_model=list[TripOut])
def list_my_trips(
    db: Session = Depends(get_db),
    driver: Driver = Depends(get_current_driver),
):
    """Driver-accessible endpoint — returns only the authenticated driver's own trips."""
    trips = db.query(Trip).filter(Trip.driver_id == driver.id).order_by(Trip.start_time.desc()).all()
    vehicle_map = {v.id: v for v in db.query(Vehicle).all()}
    incident_counts: dict[str, int] = {}
    for inc in db.query(Incident).filter(Incident.driver_id == driver.id, Incident.trip_id.isnot(None)).all():
        if inc.trip_id:
            incident_counts[inc.trip_id] = incident_counts.get(inc.trip_id, 0) + 1
    return [
        trip_to_dict(t, driver=driver, vehicle=vehicle_map.get(t.vehicle_id),
                     incident_count=incident_counts.get(t.id, 0))
        for t in trips
    ]


@router.get("/{trip_id}", response_model=TripOut)
def get_trip(
    trip_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    trip = db.query(Trip).filter(Trip.id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail=f"Trip '{trip_id}' not found")

    driver = db.query(Driver).filter(Driver.id == trip.driver_id).first()
    vehicle = db.query(Vehicle).filter(Vehicle.id == trip.vehicle_id).first()
    incident_count = db.query(Incident).filter(Incident.trip_id == trip.id).count()

    if current_user.role in MANAGER_ROLES:
        return trip_to_dict(trip, driver, vehicle, incident_count)

    if current_user.role == "driver":
        own = db.query(Driver).filter(Driver.user_id == current_user.id).first()
        if own is None or trip.driver_id != own.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You may only access your own trips.",
            )
        return trip_to_dict(trip, driver, vehicle, incident_count)

    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")


def _start_trip(db: Session, driver: Driver, vehicle: Vehicle, start_location: str | None, end_location: str | None,
                destination_lat: float | None = None, destination_lng: float | None = None,
                camera_mode: str | None = None, gps_source: str | None = None,
                camera_host: str | None = None, camera_port: int | None = None):
    # Serialize starts for both the driver and the vehicle. Retrying a start
    # for the same assignment returns the existing trip.
    db.execute(update(Driver).where(Driver.id == driver.id).values(status=Driver.status))
    db.execute(update(Vehicle).where(Vehicle.id == vehicle.id).values(status=Vehicle.status))
    active = db.query(Trip).filter(
        Trip.status == "in-progress", or_(Trip.driver_id == driver.id, Trip.vehicle_id == vehicle.id)
    ).all()
    if active:
        if len(active) == 1 and active[0].driver_id == driver.id and active[0].vehicle_id == vehicle.id:
            return trip_to_dict(active[0], driver, vehicle)
        raise HTTPException(409, "This driver or vehicle already has an active trip")
    driver.status = "on-trip"
    driver.assigned_vehicle_id = vehicle.id
    vehicle.status = "active"
    trip = Trip(
        driver_id=driver.id, vehicle_id=vehicle.id, start_time=datetime.now(timezone.utc),
        start_location=start_location, end_location=end_location, status="in-progress", distance_km=0,
        destination_lat=destination_lat, destination_lng=destination_lng,
        camera_mode=camera_mode, camera_host=camera_host, camera_port=camera_port, gps_source=gps_source,
    )
    db.add(trip)
    db.commit()
    return trip_to_dict(trip, driver, vehicle)


@router.post("/my-trips/start", response_model=TripOut, status_code=201)
async def start_my_trip(payload: DriverTripStart | None = None, db: Session = Depends(get_db), driver: Driver = Depends(get_current_driver)):
    if getattr(driver, "approval_status", None) not in (None, "approved") or driver.status == "suspended":
        raise HTTPException(403, "Your driver account is pending approval or suspended.")
    vehicle = db.get(Vehicle, driver.assigned_vehicle_id) if driver.assigned_vehicle_id else None
    if vehicle is None:
        raise HTTPException(409, "No vehicle assigned. Contact your fleet manager.")
    payload = payload or DriverTripStart()
    if payload.cameraMode not in {None, "webcam", "droidcam"}:
        raise HTTPException(422, "Camera mode must be webcam or droidcam")
    if payload.cameraMode == "droidcam":
        if not payload.cameraHost or payload.cameraPort is None:
            raise HTTPException(422, "DroidCam host and port are required")
        # A DroidCam stream is a physical device resource.  Keep it isolated
        # to one active trip so a second driver cannot silently steal the
        # first driver's camera session.
        camera_in_use = (db.query(Trip)
                         .filter(Trip.status == "in-progress",
                                 Trip.camera_mode == "droidcam",
                                 Trip.camera_host == payload.cameraHost,
                                 Trip.camera_port == payload.cameraPort,
                                 Trip.driver_id != driver.id)
                         .first())
        if camera_in_use:
            raise HTTPException(409, "This camera is already in use by another active trip.")
        try:
            camera_url = validate_camera_endpoint(payload.cameraHost, payload.cameraPort)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        try:
            await run_in_threadpool(_activate_droidcam_camera, camera_url)
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc
    result = _start_trip(db, driver, vehicle, payload.startLocation, payload.endLocation,
                         payload.destinationLat, payload.destinationLng, payload.cameraMode,
                         "mobile" if payload.cameraMode == "droidcam" else "device",
                         payload.cameraHost, payload.cameraPort)
    await manager.broadcast("trip_update", result)
    return result


@router.post("/my-trips/{trip_id}/end", response_model=TripOut)
async def end_my_trip(trip_id: str, db: Session = Depends(get_db), driver: Driver = Depends(get_current_driver)):
    trip = db.query(Trip).filter(Trip.id == trip_id, Trip.driver_id == driver.id).first()
    if not trip:
        raise HTTPException(404, "Trip not found")
    if trip.status == "in-progress":
        completed = db.execute(update(Trip).where(Trip.id == trip.id, Trip.status == "in-progress")
                               .values(status="completed", end_time=datetime.now(timezone.utc), gps_source=None))
        if completed.rowcount:
            driver.status = "active"
            driver.total_trips += 1
        db.commit()
        if trip.camera_mode == "droidcam":
            await run_in_threadpool(_stop_droidcam_camera)
    result = trip_to_dict(trip, driver, trip.vehicle)
    await manager.broadcast("trip_update", result)
    return result


@router.post("", response_model=TripOut, status_code=status.HTTP_201_CREATED)
def start_trip(payload: TripCreate, db: Session = Depends(get_db), _admin=Depends(require_fleet_admin)):
    driver = db.query(Driver).filter(Driver.code == payload.driverCode).first()
    if not driver:
        raise HTTPException(status_code=404, detail=f"Driver '{payload.driverCode}' not found")

    vehicle = db.query(Vehicle).filter(Vehicle.code == payload.vehicleCode).first()
    if not vehicle:
        raise HTTPException(status_code=404, detail=f"Vehicle '{payload.vehicleCode}' not found")

    if payload.cameraMode not in {None, "webcam", "droidcam"}:
        raise HTTPException(422, "Camera mode must be webcam or droidcam")
    return _start_trip(db, driver, vehicle, payload.startLocation, payload.endLocation,
                       payload.destinationLat, payload.destinationLng, payload.cameraMode,
                       "mobile" if payload.cameraMode == "droidcam" else "device",
                       payload.cameraHost, payload.cameraPort)


@router.patch("/{trip_id}", response_model=TripOut)
async def update_trip(trip_id: str, payload: TripUpdate, db: Session = Depends(get_db), _admin=Depends(require_fleet_admin)):
    trip = db.query(Trip).filter(Trip.id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail=f"Trip '{trip_id}' not found")

    driver = db.query(Driver).filter(Driver.id == trip.driver_id).first()
    vehicle = db.query(Vehicle).filter(Vehicle.id == trip.vehicle_id).first()

    if payload.status is not None:
        trip.status = payload.status
        if payload.status in {"completed", "cancelled"}:
            trip.gps_source = None
            trip.end_time = datetime.now(timezone.utc)
            if driver and driver.status == "on-trip":
                driver.status = "active"
                driver.total_trips += 1
                if payload.distanceKm:
                    driver.total_distance_km += payload.distanceKm

    if payload.endLocation is not None:
        trip.end_location = payload.endLocation

    if payload.distanceKm is not None:
        trip.distance_km = payload.distanceKm
        if vehicle:
            vehicle.odometer_km += payload.distanceKm

    if payload.destinationLat is not None:
        trip.destination_lat = payload.destinationLat
    if payload.destinationLng is not None:
        trip.destination_lng = payload.destinationLng
    if payload.cameraMode is not None:
        trip.camera_mode = payload.cameraMode

    db.commit()
    db.refresh(trip)

    incident_count = db.query(Incident).filter(Incident.trip_id == trip.id).count()
    result = trip_to_dict(trip, driver, vehicle, incident_count)
    await manager.broadcast("trip_update", result)
    return result
