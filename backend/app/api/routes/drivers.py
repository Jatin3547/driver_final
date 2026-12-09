"""Driver endpoints with role-based access control.

Fleet managers (fleet_admin/admin/manager) can list all drivers and fetch any
driver by code.

Driver-role users can only fetch their own driver record via GET /{driver_code}
(the code must match their linked driver account). The full list endpoint
(/api/drivers) is manager-only.
"""

from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import MANAGER_ROLES, get_current_user, get_db, require_fleet_admin
from app.models import Driver, Trip, User, Vehicle
from app.services.serializers import driver_to_dict

router = APIRouter()


@router.patch("/{driver_code}/vehicle")
def assign_driver_vehicle(driver_code: str, vehicle_code: str | None = None, db: Session = Depends(get_db), _admin: User = Depends(require_fleet_admin)):
    """Assign or unassign a vehicle; active trips cannot be disrupted."""
    driver = db.query(Driver).filter(Driver.code == driver_code).first()
    if not driver:
        raise HTTPException(status_code=404, detail="Driver not found")
    if driver.approval_status == "pending":
        raise HTTPException(status_code=409, detail="Approve the driver before assigning a vehicle")
    active = db.query(Trip).filter(Trip.driver_id == driver.id, Trip.status == "in-progress").first()
    if active and vehicle_code is None:
        raise HTTPException(status_code=409, detail="End the driver's active trip before unassigning a vehicle")
    vehicle = None
    if vehicle_code:
        vehicle = db.query(Vehicle).filter(Vehicle.code == vehicle_code).first()
        if not vehicle:
            raise HTTPException(status_code=404, detail="Vehicle not found")
        owner = db.query(Driver).filter(Driver.assigned_vehicle_id == vehicle.id, Driver.id != driver.id).first()
        if owner:
            raise HTTPException(status_code=409, detail=f"Vehicle is already assigned to {owner.code}")
        if vehicle.status in {"maintenance", "offline"}:
            raise HTTPException(status_code=409, detail="Vehicle is not available for assignment")
    driver.assigned_vehicle_id = vehicle.id if vehicle else None
    db.commit(); db.refresh(driver)
    return driver_to_dict(driver)


@router.patch("/{driver_code}/approval")
def update_driver_approval(driver_code: str, decision: str, reason: str | None = None, db: Session = Depends(get_db), admin: User = Depends(require_fleet_admin)):
    if decision not in {"approve", "reject", "suspend", "reactivate"}:
        raise HTTPException(status_code=422, detail="Unsupported approval decision")
    driver = db.query(Driver).filter(Driver.code == driver_code).first()
    if not driver:
        raise HTTPException(status_code=404, detail="Driver not found")
    if decision == "approve": driver.approval_status, driver.status, driver.approval_reason = "approved", "off-duty", None
    elif decision == "reject": driver.approval_status, driver.status, driver.approval_reason = "rejected", "suspended", (reason or "Registration rejected")[:300]
    elif decision == "suspend": driver.approval_status, driver.status = "approved", "suspended"
    else: driver.approval_status, driver.status = "approved", "off-duty"
    driver.approved_at, driver.approved_by = datetime.now(timezone.utc), admin.id
    db.commit(); db.refresh(driver)
    return driver_to_dict(driver)


@router.get("")
def list_drivers(
    db: Session = Depends(get_db),
    _admin: User = Depends(require_fleet_admin),
):
    """List all drivers — fleet managers only."""
    drivers = db.query(Driver).all()
    return [driver_to_dict(d) for d in drivers]


@router.get("/{driver_code}")
def get_driver(
    driver_code: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get a single driver by code.

    Fleet managers can fetch any driver.
    Driver-role users can only fetch their own record.
    """
    driver = db.query(Driver).filter(Driver.code == driver_code).first()
    if not driver:
        raise HTTPException(status_code=404, detail=f"Driver '{driver_code}' not found")

    # Fleet managers always have access
    if current_user.role in MANAGER_ROLES:
        return driver_to_dict(driver)

    # Drivers may only access their own record
    if current_user.role == "driver":
        if driver.user_id != current_user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You may only access your own driver record.",
            )
        return driver_to_dict(driver)

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Access denied.",
    )
