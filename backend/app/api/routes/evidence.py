"""Evidence metadata, video streaming, upload, and integrity endpoints.

Stores genuine MP4 files and snapshots on the filesystem outside SQLite,
enforces 500 MB quota and 7-day retention, verifies SHA-256 hashes,
and streams MP4 video with HTTP 206 Partial Content range seeking.
"""

from datetime import datetime, timedelta, timezone
from uuid import uuid4
from typing import Optional

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.api.deps import get_current_driver, get_db, MANAGER_ROLES
from app.core.config import settings
from app.core.security import decode_access_token
from app.models import Driver, Evidence, Incident, SafetyEvent, User, Vehicle
from app.schemas.evidence import (
    EvidenceCreate,
    EvidenceHashVerifyOut,
    EvidenceOut,
    EvidenceProtectUpdate,
)
from app.services.evidence_manager import (
    get_storage_stats,
    release_recording_slot,
    reserve_recording_slot,
    run_retention_cleanup,
)
from app.services.serializers import evidence_to_dict
from app.services.evidence_trace import evidence_trace
from app.services.storage import get_storage_provider
from app.services.video_service import (
    check_is_splash_or_static,
    compute_sha256,
    convert_webm_to_mp4,
    extract_snapshot_from_video,
    validate_mp4_playable,
    verify_sha256,
)

def _require_evidence_manager(
    token: Optional[str] = Query(None),
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db),
) -> User:
    """Evidence contains sensitive footage, so every operation is manager-only.

    Query tokens are supported for browser video/image elements that cannot set
    an Authorization header; regular API calls continue to use bearer headers.
    """
    current_user = _get_user_or_token(token, authorization, db)
    if current_user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    if current_user.role not in MANAGER_ROLES:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Fleet manager access required.")
    return current_user


router = APIRouter(dependencies=[Depends(_require_evidence_manager)])
driver_router = APIRouter()


@driver_router.post("/driver-upload/{incident_id}", response_model=EvidenceOut, status_code=status.HTTP_201_CREATED)
async def upload_driver_incident_evidence(
    incident_id: str,
    video: UploadFile = File(...),
    snapshot: Optional[UploadFile] = File(None),
    pre_event_seconds: float = Form(5.0),
    post_event_seconds: float = Form(10.0),
    event_timestamp: Optional[str] = Form(None),
    driver: Driver = Depends(get_current_driver),
    db: Session = Depends(get_db),
    clip_start_seconds: float = Form(0, ge=0, le=604800),
):
    """Allow a driver to upload evidence only for an incident linked to their profile."""
    evidence_trace("driver_upload_received", incidentId=incident_id, bytes=video.size)
    incident = db.query(Incident).filter(Incident.id == incident_id).first()
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    if incident.driver_id != driver.id:
        evidence_trace("driver_upload_rejected", incidentId=incident_id, status=403)
        raise HTTPException(status_code=403, detail="You may upload evidence only for your own incident")
    video_media_type = (video.content_type or "").split(";", 1)[0].strip().lower()
    if video_media_type not in {"video/webm", "video/mp4"}:
        raise HTTPException(status_code=415, detail="Incident evidence must be a WebM or MP4 video")
    if video.size is not None and video.size > 25 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Incident video exceeds the 25 MB limit")
    if snapshot and snapshot.size is not None and snapshot.size > 2 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Incident snapshot exceeds the 2 MB limit")
    return await _save_incident_evidence(
        incident_id,
        video,
        snapshot,
        pre_event_seconds,
        post_event_seconds,
        event_timestamp,
        db,
        clip_start_seconds=clip_start_seconds,
        driver_upload=True,
    )


def _get_user_or_token(
    token: Optional[str] = Query(None),
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db),
) -> Optional[User]:
    """Helper to authenticate user via either Authorization header or ?token query param (for <video> / <img> tags)."""
    raw_token = None
    if authorization and authorization.startswith("Bearer "):
        raw_token = authorization.split(" ")[1]
    elif token:
        raw_token = token

    if not raw_token:
        return None

    email = decode_access_token(raw_token)
    if not email:
        return None
    return db.query(User).filter(User.email == email, User.is_active.is_(True)).first()


def _stored_evidence_metadata(ev: Evidence, driver: Driver | None, vehicle: Vehicle | None) -> dict:
    result = evidence_to_dict(
        ev, driver_code=driver.code if driver else None, vehicle_code=vehicle.code if vehicle else None
    )
    provider = get_storage_provider()
    if result["status"] == "available" and not provider.exists(ev.file_path):
        result["status"] = "failed"
        result["errorMessage"] = "The video file is missing from evidence storage. Restore the original recording to play or download it."
        result["streamUrl"] = None
    if ev.snapshot_path and not provider.exists(ev.snapshot_path):
        result["snapshotUrl"] = None
    return result


@router.get("/storage-stats")
def storage_stats(current_user: Optional[User] = Depends(_get_user_or_token)):
    return get_storage_stats()


@router.post("/cleanup")
def trigger_retention_cleanup(
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(_get_user_or_token),
):
    return run_retention_cleanup(db)


@router.get("/{evidence_id}", response_model=EvidenceOut)
def get_evidence_metadata(
    evidence_id: str,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(_get_user_or_token),
):
    ev = db.query(Evidence).filter(Evidence.id == evidence_id).first()
    if not ev:
        raise HTTPException(status_code=404, detail=f"Evidence '{evidence_id}' not found")

    driver = db.query(Driver).filter(Driver.id == ev.driver_id).first()
    vehicle = db.query(Vehicle).filter(Vehicle.id == ev.vehicle_id).first()

    return _stored_evidence_metadata(ev, driver, vehicle)


@router.get("/incident/{incident_id}", response_model=EvidenceOut)
def get_incident_evidence(
    incident_id: str,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(_get_user_or_token),
):
    ev = db.query(Evidence).filter(Evidence.incident_id == incident_id).first()
    if not ev:
        raise HTTPException(status_code=404, detail=f"No evidence record for incident '{incident_id}'")

    driver = db.query(Driver).filter(Driver.id == ev.driver_id).first()
    vehicle = db.query(Vehicle).filter(Vehicle.id == ev.vehicle_id).first()

    return _stored_evidence_metadata(ev, driver, vehicle)


@router.post("", response_model=EvidenceOut, status_code=status.HTTP_201_CREATED)
def create_evidence_record(payload: EvidenceCreate, db: Session = Depends(get_db)):
    incident = db.query(Incident).filter(Incident.id == payload.incidentId).first()
    if not incident:
        raise HTTPException(status_code=404, detail=f"Incident '{payload.incidentId}' not found")
    _require_recording_source(db, incident, driver_upload=False)

    driver = db.query(Driver).filter(Driver.id == payload.driverId).first()
    if not driver:
        driver = db.query(Driver).filter(Driver.code == payload.driverId).first()
    if not driver:
        raise HTTPException(status_code=404, detail=f"Driver '{payload.driverId}' not found")

    vehicle = db.query(Vehicle).filter(Vehicle.id == payload.vehicleId).first()
    if not vehicle:
        vehicle = db.query(Vehicle).filter(Vehicle.code == payload.vehicleId).first()

    provider = get_storage_provider()
    try:
        video_key = provider.storage_key(payload.filePath) if payload.filePath else ""
        snapshot_key = provider.storage_key(payload.snapshotPath) if payload.snapshotPath else None
    except (ValueError, OSError, RuntimeError):
        raise HTTPException(status_code=422, detail="Evidence paths must resolve inside evidence storage")

    evidence_status = payload.status or "available"
    error_message = payload.errorMessage
    if evidence_status == "available":
        video_path = provider.get_file_path(video_key)
        if video_path is None:
            evidence_status, error_message = "failed", "No physical video was supplied with the evidence record."
        else:
            playable, _, _, details = validate_mp4_playable(video_path)
            if not playable:
                evidence_status, error_message = "failed", details

    ev = Evidence(
        incident_id=incident.id,
        safety_event_id=payload.safetyEventId,
        driver_id=driver.id,
        vehicle_id=vehicle.id if vehicle else incident.vehicle_id,
        trip_id=payload.tripId,
        file_path=video_key,
        file_type=payload.fileType,
        file_size_bytes=payload.fileSizeBytes,
        duration_seconds=payload.durationSeconds,
        pre_event_seconds=payload.preEventSeconds,
        post_event_seconds=payload.postEventSeconds,
        is_protected=payload.isProtected,
        status=evidence_status,
        error_message=error_message,
        sha256_hash=payload.sha256Hash,
        snapshot_path=snapshot_key,
        cloud_upload_status=payload.cloudUploadStatus,
    )
    db.add(ev)
    db.commit()
    db.refresh(ev)

    return _stored_evidence_metadata(ev, driver, vehicle)


@router.post("/upload/{incident_id}", response_model=EvidenceOut, status_code=status.HTTP_201_CREATED)
async def upload_incident_evidence(
    incident_id: str,
    video: UploadFile = File(...),
    snapshot: Optional[UploadFile] = File(None),
    pre_event_seconds: float = Form(5.0),
    post_event_seconds: float = Form(10.0),
    event_timestamp: Optional[str] = Form(None),
    db: Session = Depends(get_db),
    clip_start_seconds: float = Form(0, ge=0, le=604800),
):
    return await _save_incident_evidence(
        incident_id, video, snapshot, pre_event_seconds, post_event_seconds, event_timestamp, db,
        clip_start_seconds=clip_start_seconds, driver_upload=False,
    )


def _require_recording_source(db: Session, incident: Incident, *, driver_upload: bool) -> None:
    if incident.safety_event_id and not driver_upload:
        event = db.get(SafetyEvent, incident.safety_event_id)
        if event is not None and event.source == "browser_live":
            raise HTTPException(status_code=403, detail="Evidence for this incident must come from its driver camera session")


async def _save_incident_evidence(
    incident_id: str, video: UploadFile, snapshot: UploadFile | None,
    pre_event_seconds: float, post_event_seconds: float, event_timestamp: str | None,
    db: Session, *, clip_start_seconds: float, driver_upload: bool,
):
    """Receives browser-recorded WebM footage, enforces storage quota, transcodes
    to genuine playable MP4 via FFmpeg, extracts/validates snapshot, computes SHA-256 digest,
    and links evidence to the incident.
    """
    incident = db.query(Incident).filter(Incident.id == incident_id).first()
    if not incident:
        raise HTTPException(status_code=404, detail=f"Incident '{incident_id}' not found")
    _require_recording_source(db, incident, driver_upload=driver_upload)

    evidence_trace("upload_accepted", incidentId=incident_id, bytes=video.size, clipStartSeconds=clip_start_seconds)
    provider = get_storage_provider()
    existing_ev = db.query(Evidence).filter(Evidence.incident_id == incident_id).first()
    if existing_ev and existing_ev.status == "available" and provider.exists(existing_ev.file_path):
        driver = db.get(Driver, incident.driver_id)
        vehicle = db.get(Vehicle, incident.vehicle_id) if incident.vehicle_id else None
        return _stored_evidence_metadata(existing_ev, driver, vehicle)

    # Reserve quota slot for in-progress processing
    if not reserve_recording_slot():
        # Record failed evidence row so incident has permanent record of failure
        if not existing_ev:
            existing_ev = Evidence(
                incident_id=incident.id,
                driver_id=incident.driver_id,
                vehicle_id=incident.vehicle_id or "",
                file_path="",
                status="failed",
                error_message=f"Storage quota exceeded ({settings.evidence_max_storage_mb} MB limit reached)",
            )
            db.add(existing_ev)
            db.commit()
            db.refresh(existing_ev)
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Storage quota of {settings.evidence_max_storage_mb} MB is exhausted. Evidence recording rejected.",
        )

    # Use unique output names so simultaneous uploads never overwrite a clip.
    artifact_name = f"{incident.id}_{uuid4().hex}"
    final_mp4_name = f"{artifact_name}.mp4"
    final_snap_name = f"{artifact_name}_snapshot.jpg"
    temp_webm_path = None
    try:
        content_type = (video.content_type or "").partition(";")[0]
        extension = "mp4" if content_type == "video/mp4" else "webm"
        temp_webm_path = provider.path_for_key(f"staging/{artifact_name}_raw.{extension}")
        temp_webm_path.parent.mkdir(parents=True, exist_ok=True)
        final_mp4_path = provider.path_for_key(final_mp4_name)
        final_snap_path = provider.path_for_key(final_snap_name)

        # Write incoming WebM bytes to staging
        with open(temp_webm_path, "wb") as f_out:
            while chunk := await video.read(65536):
                f_out.write(chunk)
        snapshot_bytes = await snapshot.read(2 * 1024 * 1024 + 1) if snapshot is not None else b""
        if len(snapshot_bytes) > 2 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Incident snapshot exceeds the 2 MB limit")

        # Transcode WebM to genuine playable MP4 using FFmpeg
        evidence_trace("upload_staged", incidentId=incident_id, bytes=temp_webm_path.stat().st_size)
        transcode_ok, transcode_details = await run_in_threadpool(
            convert_webm_to_mp4, temp_webm_path, final_mp4_path, clip_start_seconds=clip_start_seconds
        )
        # An overlapping retry can complete while FFmpeg is running. Keep the
        # first successfully linked video and discard only this retry's output.
        db.expire_all()
        completed = db.query(Evidence).filter(Evidence.incident_id == incident_id).first()
        if completed and completed.status == "available" and provider.exists(completed.file_path):
            final_mp4_path.unlink(missing_ok=True)
            driver = db.get(Driver, incident.driver_id)
            vehicle = db.get(Vehicle, incident.vehicle_id) if incident.vehicle_id else None
            return _stored_evidence_metadata(completed, driver, vehicle)

        if not transcode_ok:
            evidence_trace("transcode_failed", incidentId=incident_id, error=transcode_details)
            # Transcoding failed
            ev = db.query(Evidence).filter(Evidence.incident_id == incident_id).first()
            if not ev:
                ev = Evidence(
                    incident_id=incident.id,
                    driver_id=incident.driver_id,
                    vehicle_id=incident.vehicle_id or "",
                    file_path="",
                    status="failed",
                    error_message=f"FFmpeg transcode failed: {transcode_details}",
                )
                db.add(ev)
            else:
                ev.status = "failed"
                ev.error_message = f"FFmpeg transcode failed: {transcode_details}"
            db.commit()
            db.refresh(ev)
            driver = db.query(Driver).filter(Driver.id == incident.driver_id).first()
            vehicle = db.query(Vehicle).filter(Vehicle.id == incident.vehicle_id).first() if incident.vehicle_id else None
            return evidence_to_dict(ev, driver_code=driver.code if driver else None, vehicle_code=vehicle.code if vehicle else None)

        # Validate playability & duration
        is_playable, frame_count, duration, play_details = validate_mp4_playable(final_mp4_path)
        if not is_playable:
            evidence_trace("validation_failed", incidentId=incident_id, error=play_details)
            ev = db.query(Evidence).filter(Evidence.incident_id == incident_id).first()
            if not ev:
                ev = Evidence(
                    incident_id=incident.id,
                    driver_id=incident.driver_id,
                    vehicle_id=incident.vehicle_id or "",
                    file_path=final_mp4_name,
                    status="failed",
                    error_message=f"Playability validation failed: {play_details}",
                )
                db.add(ev)
            else:
                ev.status = "failed"
                ev.error_message = f"Playability validation failed: {play_details}"
            db.commit()
            db.refresh(ev)
            driver = db.query(Driver).filter(Driver.id == incident.driver_id).first()
            vehicle = db.query(Vehicle).filter(Vehicle.id == incident.vehicle_id).first() if incident.vehicle_id else None
            return evidence_to_dict(ev, driver_code=driver.code if driver else None, vehicle_code=vehicle.code if vehicle else None)

        # Reject DroidCam splash screen or static placeholder footage
        is_splash, splash_reason = check_is_splash_or_static(final_mp4_path)
        if is_splash:
            evidence_trace("validation_failed", incidentId=incident_id, error=splash_reason)
            ev = db.query(Evidence).filter(Evidence.incident_id == incident_id).first()
            error_msg = f"Evidence rejected: {splash_reason}. Live driver video required."
            if not ev:
                ev = Evidence(
                    incident_id=incident.id,
                    driver_id=incident.driver_id,
                    vehicle_id=incident.vehicle_id or "",
                    file_path=final_mp4_name,
                    status="failed",
                    error_message=error_msg,
                )
                db.add(ev)
            else:
                ev.status = "failed"
                ev.error_message = error_msg
            db.commit()
            db.refresh(ev)
            driver = db.query(Driver).filter(Driver.id == incident.driver_id).first()
            vehicle = db.query(Vehicle).filter(Vehicle.id == incident.vehicle_id).first() if incident.vehicle_id else None
            return evidence_to_dict(ev, driver_code=driver.code if driver else None, vehicle_code=vehicle.code if vehicle else None)

        # Compute SHA-256 digest of the finalized MP4
        file_sha256 = compute_sha256(final_mp4_path)
        file_size = final_mp4_path.stat().st_size
        evidence_trace("video_saved", incidentId=incident_id, storageKey=final_mp4_name, bytes=file_size, duration=duration)

        # Handle Snapshot (use provided JPEG or extract from MP4 at pre_event timestamp)
        has_snapshot = False
        if snapshot_bytes:
            final_snap_path.write_bytes(snapshot_bytes)
            if final_snap_path.exists() and final_snap_path.stat().st_size > 0:
                has_snapshot = True

        if not has_snapshot:
            # Auto-extract snapshot at trigger point (pre_event_seconds)
            has_snapshot = extract_snapshot_from_video(
                final_mp4_path,
                final_snap_path,
                timestamp_seconds=pre_event_seconds,
            )

        # Parse event timestamp
        parsed_event_ts = None
        if event_timestamp:
            try:
                parsed_event_ts = datetime.fromisoformat(event_timestamp.replace("Z", "+00:00"))
            except Exception:
                parsed_event_ts = incident.timestamp
        else:
            parsed_event_ts = incident.timestamp

        now_utc = datetime.now(timezone.utc)
        expires_at = now_utc + timedelta(days=settings.evidence_retention_days)

        ev = db.query(Evidence).filter(Evidence.incident_id == incident_id).first()
        if not ev:
            ev = Evidence(
                incident_id=incident.id,
                safety_event_id=incident.safety_event_id,
                driver_id=incident.driver_id,
                vehicle_id=incident.vehicle_id or "",
                trip_id=incident.trip_id,
                file_path=final_mp4_name,
                file_type="video/mp4",
                file_size_bytes=file_size,
                duration_seconds=duration,
                pre_event_seconds=pre_event_seconds,
                post_event_seconds=post_event_seconds,
                retention_days=settings.evidence_retention_days,
                is_protected=False,
                snapshot_path=final_snap_name if has_snapshot else None,
                sha256_hash=file_sha256,
                status="available",
                cloud_upload_status="pending",
                event_timestamp=parsed_event_ts,
                recording_start_timestamp=now_utc - timedelta(seconds=duration),
                recording_end_timestamp=now_utc,
                expires_at=expires_at,
            )
            db.add(ev)
        else:
            ev.file_path = final_mp4_name
            ev.file_type = "video/mp4"
            ev.file_size_bytes = file_size
            ev.duration_seconds = duration
            ev.pre_event_seconds = pre_event_seconds
            ev.post_event_seconds = post_event_seconds
            ev.sha256_hash = file_sha256
            ev.snapshot_path = final_snap_name if has_snapshot else None
            ev.status = "available"
            ev.error_message = None
            ev.event_timestamp = parsed_event_ts
            ev.expires_at = expires_at

        db.commit()
        db.refresh(ev)
        evidence_trace("evidence_committed", incidentId=incident_id, evidenceId=ev.id, status=ev.status)

        # Broadcast evidence upload completion over WebSocket so dashboard reloads in real-time
        try:
            from app.websocket.manager import manager
            await manager.broadcast("evidence_uploaded", {
                "incidentId": incident_id,
                "evidenceId": ev.id,
                "status": ev.status,
            })
            evidence_trace("evidence_event_sent", incidentId=incident_id, evidenceId=ev.id, subscribers=manager.connection_count)
        except Exception as exc:
            evidence_trace("evidence_event_failed", incidentId=incident_id, error=type(exc).__name__)

        driver = db.query(Driver).filter(Driver.id == incident.driver_id).first()
        vehicle = db.query(Vehicle).filter(Vehicle.id == incident.vehicle_id).first() if incident.vehicle_id else None

        return evidence_to_dict(
            ev,
            driver_code=driver.code if driver else None,
            vehicle_code=vehicle.code if vehicle else None,
        )

    except Exception as exc:
        evidence_trace("upload_failed", incidentId=incident_id, error=type(exc).__name__)
        raise
    finally:
        release_recording_slot()
        # Clean up temporary staging webm
        if temp_webm_path is not None and temp_webm_path.exists():
            try:
                temp_webm_path.unlink()
            except OSError:
                pass


@router.get("/{evidence_id}/stream")
def stream_evidence_video(
    evidence_id: str,
    db: Session = Depends(get_db),
):
    """Serve browser-playable video with standard HTTP byte range support."""
    ev = db.query(Evidence).filter(Evidence.id == evidence_id).first()
    file_path = get_storage_provider().get_file_path(ev.file_path) if ev else None
    evidence_trace("video_stream_requested", evidenceId=evidence_id, incidentId=ev.incident_id if ev else None,
                   found=file_path is not None)
    if file_path is None:
        raise HTTPException(status_code=404, detail="Evidence video file not found on disk")

    return FileResponse(file_path, media_type="video/mp4", headers={"Cache-Control": "private, no-store"})


@router.get("/{evidence_id}/snapshot")
def get_evidence_snapshot(
    evidence_id: str,
    token: Optional[str] = Query(None),
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db),
):
    ev = db.query(Evidence).filter(Evidence.id == evidence_id).first()
    if not ev:
        raise HTTPException(status_code=404, detail="Evidence not found")

    provider = get_storage_provider()
    if ev.snapshot_path:
        snap_path = provider.get_file_path(ev.snapshot_path)
        if snap_path and snap_path.exists():
            return FileResponse(snap_path, media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})

    raise HTTPException(status_code=404, detail="Evidence snapshot file not found on disk")


@router.get("/{evidence_id}/download")
def download_evidence_file(
    evidence_id: str,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(_get_user_or_token),
):
    ev = db.query(Evidence).filter(Evidence.id == evidence_id).first()
    if not ev:
        raise HTTPException(status_code=404, detail=f"Evidence '{evidence_id}' not found")

    provider = get_storage_provider()
    file_path = provider.get_file_path(ev.file_path)
    if file_path and file_path.exists():
        return FileResponse(
            path=str(file_path),
            media_type="video/mp4",
            filename=file_path.name,
            headers={"Cache-Control": "private, no-store"},
        )

    raise HTTPException(status_code=404, detail="Evidence file missing or expired")


@router.get("/{evidence_id}/verify-hash", response_model=EvidenceHashVerifyOut)
def verify_evidence_hash(
    evidence_id: str,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(_get_user_or_token),
):
    """Calculates SHA-256 digest directly from file on disk and verifies integrity."""
    ev = db.query(Evidence).filter(Evidence.id == evidence_id).first()
    if not ev:
        raise HTTPException(status_code=404, detail="Evidence not found")

    provider = get_storage_provider()
    file_path = provider.get_file_path(ev.file_path)
    if not file_path or not file_path.exists():
        return EvidenceHashVerifyOut(
            evidenceId=evidence_id,
            matches=False,
            storedHash=ev.sha256_hash,
            computedHash=None,
            details="Evidence file is not present on disk",
        )

    computed = compute_sha256(file_path)
    matches = (computed.lower() == (ev.sha256_hash or "").lower())

    return EvidenceHashVerifyOut(
        evidenceId=evidence_id,
        matches=matches,
        storedHash=ev.sha256_hash,
        computedHash=computed,
        details="SHA-256 integrity verified" if matches else "Hash mismatch: file has been modified or corrupted",
    )


@router.patch("/{evidence_id}/protect", response_model=EvidenceOut)
def toggle_evidence_protection(
    evidence_id: str,
    payload: EvidenceProtectUpdate,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(_get_user_or_token),
):
    ev = db.query(Evidence).filter(Evidence.id == evidence_id).first()
    if not ev:
        raise HTTPException(status_code=404, detail=f"Evidence '{evidence_id}' not found")

    ev.is_protected = payload.isProtected
    db.commit()
    db.refresh(ev)

    driver = db.query(Driver).filter(Driver.id == ev.driver_id).first()
    vehicle = db.query(Vehicle).filter(Vehicle.id == ev.vehicle_id).first()

    return _stored_evidence_metadata(ev, driver, vehicle)
