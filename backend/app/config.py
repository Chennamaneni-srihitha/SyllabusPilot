from pathlib import Path
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Application settings loaded from backend/.env with safe local defaults."""

    app_name: str = "SyllabusPilot API"
    # Local development default only; independent/production deployments must set
    # a unique, stable APP_INSTANCE_ID env var to avoid cross-instance UID collisions.
    app_instance_id: str = "syllabuspilot-local-default"
    database_url: str = "sqlite:///./syllabus_pilot.db"
    frontend_url: str = "http://localhost:5173"
    jwt_secret_key: str = "dev-only-syllabuspilot-secret-key-change-in-prod-9f3a7c2e"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 1440
    google_client_id: str = ""
    syllabus_parser_mode: Literal["local", "gemini"] = "local"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    gemini_timeout_seconds: int = 45
    max_syllabus_pdf_mb: int = 10
    syllabus_draft_ttl_minutes: int = 120

    @field_validator("syllabus_parser_mode", mode="before")
    @classmethod
    def normalize_syllabus_parser_mode(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().lower()
        return value

    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
