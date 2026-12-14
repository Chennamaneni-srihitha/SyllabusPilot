from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class RegisterRequest(BaseModel):
    """Input payload for creating a new email/password student account."""

    name: str = Field(min_length=1, max_length=120)
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Name cannot be blank.")
        return cleaned

    @field_validator("password")
    @classmethod
    def validate_password_bytes(cls, value: str) -> str:
        if len(value.encode("utf-8")) > 72:
            raise ValueError("Password cannot exceed 72 bytes.")
        return value


class LoginRequest(BaseModel):
    """Input payload for logging in with email and password."""

    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class GoogleAuthRequest(BaseModel):
    """Input payload containing the Google ID token returned by Google Sign-In."""

    id_token: str = Field(min_length=10)

    @field_validator("id_token")
    @classmethod
    def validate_id_token(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 10:
            raise ValueError("Invalid Google ID token.")
        return cleaned


class UserOut(BaseModel):
    """Safe public representation of a User (never includes hashed_password)."""

    id: int
    email: EmailStr
    name: str
    auth_provider: str
    timezone: str
    weekday_max_minutes: int
    weekend_max_minutes: int
    default_session_minutes: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class TokenResponse(BaseModel):
    """JWT access token response returned after login or registration."""

    access_token: str
    token_type: str = "bearer"
    user: UserOut


class PreferencesUpdate(BaseModel):
    """Partial update payload for user profile and daily study capacity."""

    name: str | None = Field(default=None, min_length=1, max_length=120)
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    weekday_max_minutes: int | None = Field(default=None, ge=30, le=720)
    weekend_max_minutes: int | None = Field(default=None, ge=30, le=720)
    default_session_minutes: int | None = Field(default=None, ge=15, le=180)

    @field_validator("name", "timezone")
    @classmethod
    def validate_non_blank(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be blank.")
        return cleaned
