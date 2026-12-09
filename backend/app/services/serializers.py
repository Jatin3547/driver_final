"""Converts SQLAlchemy model instances into plain dicts whose keys match
the frontend TypeScript types exactly (camelCase, `id` = human-readable
code like "DRV-001" rather than the internal UUID primary key).

Centralizing this here means every route returns a consistent shape and
there is exactly one place to update if the contract ever changes.
"""

from datetime import datetime, timezone

from app.models import Alert, Driver, GPSLocation, Incident, SafetyEvent, Vehicle
from app.core.config import settings


def _iso(dt: datetime) -> str:
    """SQLite strips tzinfo on round-trip; re-attach UTC before formatting
    so the frontend's `new Date(iso)` doesn't misinterpret it as local
    time. All timestamps in this system are stored/generated in UTC."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def driver_to_dict(d: Driver) -> dict:
    return {
        "id": d.code,
        "name": d.name,
        "licenseNumber": d.license_number,
        "phone": d.phone,
        "email": d.email,
        "status": d.status,
        "safetyScore": d.safety_score,
        "assignedVehicleId": d.assigned_vehicle.code if d.assigned_vehicle else None,
        "joinedDate": d.joined_date.isoformat(),
        "totalTrips": d.total_trips,
        "totalDistanceKm": d.total_distance_km,
        "incidentCount": d.incident_count,
        "dateOfBirth": d.date_of_birth.isoformat() if d.date_of_birth else None,
        "licenseExpiry": d.license_expiry.isoformat() if d.license_expiry else None,
        "drivingExperienceYears": d.driving_experience_years,
        "address": d.address,
        "emergencyContactName": d.emergency_contact_name,
        "emergencyContactPhone": d.emergency_contact_phone,
        "approvalStatus": getattr(d, "approval_status", None) or "approved",
        "approvalReason": getattr(d, "approval_reason", None),
    }


def vehicle_to_dict(v: Vehicle) -> dict:
    return {
        "id": v.code,
        "plateNumber": v.plate_number,
        "model": v.model,
        "make": v.make,
        "year": v.year,
        "type": v.type,
        "status": v.status,
        "assignedDriverId": v.assigned_driver.code if v.assigned_driver else None,
        "odometerKm": v.odometer_km,
        "fuelLevel": v.fuel_level,
        "lastServiceDate": v.last_service_date.isoformat() if v.last_service_date else "",
        "nextServiceDueKm": v.next_service_due_km,
    }


def incident_to_dict(i: Incident, driver: Driver | None, vehicle: Vehicle | None) -> dict:
    evidence_id = i.evidence.id if hasattr(i, "evidence") and i.evidence else None
    snapshot_url = (
        f"/api/evidence/{evidence_id}/snapshot"
        if (evidence_id and getattr(i.evidence, "snapshot_path", None))
        else (f"/api/evidence/{evidence_id}/download" if evidence_id else None)
    )
    return {
        "id": i.id,
        "driverId": driver.code if driver else i.driver_id,
        "vehicleId": vehicle.code if vehicle else (i.vehicle_id if i.vehicle_id else None),
        "tripId": i.trip_id,
        "evidenceId": evidence_id,
        "type": i.type,
        "severity": i.severity,
        "status": i.status,
        "timestamp": _iso(i.timestamp),
        "location": i.location,
        "description": i.description,
        "cameraSource": getattr(i, "camera_source", None),
        "acknowledgedBy": i.acknowledged_by,
        "snapshotUrl": snapshot_url,
    }


def trip_to_dict(t, driver: Driver | None = None, vehicle: Vehicle | None = None, incident_count: int = 0) -> dict:
    return {
        "id": t.id,
        "vehicleId": vehicle.code if vehicle else t.vehicle_id,
        "driverId": driver.code if driver else t.driver_id,
        "startTime": _iso(t.start_time),
        "endTime": _iso(t.end_time) if t.end_time else None,
        "startLocation": t.start_location,
        "endLocation": t.end_location,
        "destinationLat": t.destination_lat,
        "destinationLng": t.destination_lng,
        "cameraMode": t.camera_mode,
        "cameraHost": getattr(t, "camera_host", None),
        "cameraPort": getattr(t, "camera_port", None),
        "distanceKm": t.distance_km,
        "status": t.status,
        "gpsSource": t.gps_source,
        "driverName": driver.name if driver else None,
        "driverCode": driver.code if driver else None,
        "vehiclePlate": vehicle.plate_number if vehicle else None,
        "vehicleCode": vehicle.code if vehicle else None,
        "incidentCount": incident_count,
    }


def evidence_to_dict(e, driver_code: str | None = None, vehicle_code: str | None = None) -> dict:
    return {
        "id": e.id,
        "incidentId": e.incident_id,
        "safetyEventId": e.safety_event_id,
        "driverId": driver_code or e.driver_id,
        "vehicleId": vehicle_code or e.vehicle_id,
        "tripId": e.trip_id,
        "fileType": e.file_type,
        "fileSizeBytes": e.file_size_bytes,
        "durationSeconds": e.duration_seconds,
        "preEventSeconds": e.pre_event_seconds,
        "postEventSeconds": e.post_event_seconds,
        "retentionDays": e.retention_days,
        "isProtected": e.is_protected,
        "status": getattr(e, "status", "available") or "available",
        "errorMessage": getattr(e, "error_message", None),
        "sha256Hash": getattr(e, "sha256_hash", None),
        "cloudUploadStatus": getattr(e, "cloud_upload_status", "pending") or "pending",
        "createdAt": _iso(e.created_at),
        "eventTimestamp": _iso(e.event_timestamp) if getattr(e, "event_timestamp", None) else None,
        "downloadUrl": f"/api/evidence/{e.id}/download",
        "streamUrl": f"/api/evidence/{e.id}/stream",
        "snapshotUrl": f"/api/evidence/{e.id}/snapshot" if getattr(e, "snapshot_path", None) else None,
    }


def alert_to_dict(a: Alert, driver: Driver | None, vehicle: Vehicle | None) -> dict:
    return {
        "id": a.id,
        "type": a.type,
        "severity": a.severity,
        "driverId": driver.code if driver else None,
        "vehicleId": vehicle.code if vehicle else None,
        "message": a.message,
        "timestamp": _iso(a.timestamp),
        "read": a.read,
    }


def gps_to_dict(g: GPSLocation, vehicle_code: str, driver_code: str | None = None) -> dict:
    age_seconds = max(0.0, (datetime.now(timezone.utc) - _aware(g.timestamp)).total_seconds())
    live = g.source == "live"
    stale = age_seconds > settings.gps_stale_after_seconds
    trip = g.trip
    stopped = bool((live and trip is None) or (trip and (
        trip.status != "in-progress" or
        (trip.gps_source != g.receiver if live else trip.gps_source != "simulation")
    )))
    return {
        "vehicleId": vehicle_code,
        "driverId": g.driver.code if g.driver else driver_code,
        "tripId": g.trip_id,
        "tripStatus": trip.status if trip else None,
        "receiver": g.receiver,
        "lat": g.latitude,
        "lng": g.longitude,
        "speedKmh": getattr(g, "reported_speed_kmh", None) if g.source == "live" else g.speed_kmh,
        "heading": getattr(g, "reported_heading", None) if g.source == "live" else g.heading,
        "accelerationMs2": g.acceleration_ms2,
        "accuracyM": getattr(g, "accuracy_m", None),
        "source": g.source,
        "gpsStatus": "stopped" if stopped else "stale" if stale else ("live" if live else "simulated"),
        "staleAfterSeconds": settings.gps_stale_after_seconds,
        "timestamp": _iso(g.timestamp),
    }


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def safety_event_to_dict(e: SafetyEvent, driver_code: str, vehicle_code: str) -> dict:
    return {
        "id": e.id,
        "driverId": driver_code,
        "vehicleId": vehicle_code,
        "type": e.event_type,
        "severity": e.severity,
        "confidence": getattr(e, "model_confidence", None),
        "durationSeconds": getattr(e, "duration_seconds", None),
        "metrics": getattr(e, "metrics", None),
        "recoveryState": getattr(e, "recovery_state", None),
        "source": e.source,
        "timestamp": _iso(e.timestamp),
        "snapshotUrl": e.snapshot_url,
    }


def monitoring_session_to_dict(status: dict, trip, driver, vehicle) -> dict:
    """Attach authoritative trip/session identity to a monitoring snapshot."""
    result = dict(status)
    if trip is None or not (result.get("lastUpdated") or result.get("frameTimestamp")):
        return result
    result.update({
        "monitoringSessionId": f"trip:{trip.id}",
        "tripId": trip.id,
        "driverId": driver.code,
        "driverName": driver.name,
        "vehicleId": vehicle.code,
        "vehiclePlate": vehicle.plate_number,
        "cameraMode": trip.camera_mode,
        "selectedCameraSource": "DroidCam" if trip.camera_mode == "droidcam" else "Webcam" if trip.camera_mode == "webcam" else "Unknown",
        "lastInferenceTimestamp": result.get("frameTimestamp") or result.get("lastUpdated"),
    })
    return result
