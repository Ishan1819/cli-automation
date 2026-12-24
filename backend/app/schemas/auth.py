from pydantic import BaseModel, EmailStr, Field


class DoctorRegisterRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=200)
    specialty: str | None = Field(default=None, max_length=100)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class DoctorLoginRequest(BaseModel):
    email: EmailStr
    password: str


class AdminRegisterRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=200)
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)


class PatientLoginRequest(BaseModel):
    email: EmailStr


class PatientSignupRequest(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=200)


class PatientOTPVerify(BaseModel):
    email: EmailStr
    code: str = Field(pattern=r"^\d{6}$")


class RefreshTokenRequest(BaseModel):
    refresh_token: str = Field(min_length=32, max_length=200)


class SessionResponse(BaseModel):
    user_id: int
    full_name: str
    clinic_name: str
    role: str
    clinic_id: int
    expires_in: int
