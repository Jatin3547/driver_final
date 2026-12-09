"""Vehicle endpoints — fleet managers only, plus a driver-owned assigned vehicle."""

from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_driver, get_db, require_fleet_admin
from app.models import Driver, User, Vehicle
from app.services.serializers import vehicle_to_dict

router = APIRouter()

class VehicleCreate(BaseModel):
    plateNumber: str = Field(min_length=2, max_length=30)
    type: str = Field(pattern="^(truck|van|car|bus)$")
    make: str = Field(min_length=1, max_length=60)
    model: str = Field(min_length=1, max_length=60)
    year: int = Field(ge=1950, le=2100)
    status: str = Field(default="idle", pattern="^(active|idle|maintenance|offline)$")

@router.post("", status_code=status.HTTP_201_CREATED)
def create_vehicle(payload: VehicleCreate, db: Session = Depends(get_db), _admin: User = Depends(require_fleet_admin)):
    if db.query(Vehicle).filter(Vehicle.plate_number == payload.plateNumber.strip().upper()).first():
        raise HTTPException(409, "A vehicle with this registration number already exists")
    codes = {row[0] for row in db.query(Vehicle.code).all()}; n = 1
    while f"VEH-{n:03d}" in codes: n += 1
    vehicle = Vehicle(code=f"VEH-{n:03d}", plate_number=payload.plateNumber.strip().upper(), type=payload.type, make=payload.make.strip(), model=payload.model.strip(), year=payload.year, status=payload.status, odometer_km=0, fuel_level=100)
    db.add(vehicle); db.commit(); db.refresh(vehicle)
    return vehicle_to_dict(vehicle)


@router.get("")
def list_vehicles(
    db: Session = Depends(get_db),
    _admin: User = Depends(require_fleet_admin),
):
    vehicles = db.query(Vehicle).all()
    return [vehicle_to_dict(v) for v in vehicles]


@router.get("/assigned")
def get_assigned_vehicle(
    db: Session = Depends(get_db),
    driver: Driver = Depends(get_current_driver),
):
    """Return the authenticated driver's assigned vehicle, if any."""
    if not driver.assigned_vehicle_id:
        raise HTTPException(status_code=404, detail="No vehicle is assigned to this driver")
    vehicle = db.query(Vehicle).filter(Vehicle.id == driver.assigned_vehicle_id).first()
    if not vehicle:
        raise HTTPException(status_code=404, detail="Assigned vehicle was not found")
    return vehicle_to_dict(vehicle)


@router.get("/{vehicle_code}")
def get_vehicle(
    vehicle_code: str,
    db: Session = Depends(get_db),
    _admin: User = Depends(require_fleet_admin),
):
    vehicle = db.query(Vehicle).filter(Vehicle.code == vehicle_code).first()
    if not vehicle:
        raise HTTPException(status_code=404, detail=f"Vehicle '{vehicle_code}' not found")
    return vehicle_to_dict(vehicle)
