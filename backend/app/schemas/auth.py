from datetime import date
from pydantic import BaseModel, EmailStr, Field


class UserRegister(BaseModel):
    email: EmailStr
    password: str
    full_name: str

    class Config:
        extra = "forbid"


class DriverRegister(BaseModel):
    first_name: str = Field(min_length=1, max_length=80)
    last_name: str = Field(min_length=1, max_length=80)
    email: EmailStr
    phone: str = Field(min_length=7, max_length=30)
    date_of_birth: date
    license_number: str = Field(min_length=3, max_length=40)
    license_expiry: date
    password: str = Field(min_length=8, max_length=128)
    address: str | None = Field(default=None, max_length=300)
    driving_experience_years: int | None = Field(default=None, ge=0, le=80)
    emergency_contact_name: str | None = Field(default=None, max_length=120)
    emergency_contact_phone: str | None = Field(default=None, max_length=30)
    policy_agreed: bool

    class Config:
        extra = "forbid"


class UserOut(BaseModel):
    id: str
    email: EmailStr
    full_name: str
    role: str
    # Present only for driver-role users: the linked Driver's code (e.g. "DRV-001")
    driver_code: str | None = None

    class Config:
        from_attributes = True


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut
