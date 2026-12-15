from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Application settings loaded from backend/.env with safe local defaults."""

    app_name: str = "SyllabusPilot API"
    database_url: str = "sqlite:///./syllabus_pilot.db"
    frontend_url: str = "http://localhost:5173"
    jwt_secret_key: str = "dev-only-syllabuspilot-secret-key-change-in-prod-9f3a7c2e"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 1440
    google_client_id: str = ""
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    gemini_timeout_seconds: int = 45
    max_syllabus_pdf_mb: int = 10
    syllabus_draft_ttl_minutes: int = 120

    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
