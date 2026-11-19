from typing import List, Union
from pydantic import AnyHttpUrl, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    # Project metadata
    PROJECT_NAME: str = "AI-Based Sustainable Event Planning Assistant"
    API_V1_STR: str = "/api/v1"
    ENVIRONMENT: str = "development"
    DEBUG: bool = True
    LOG_LEVEL: str = "INFO"

    # Security & Authentication
    SECRET_KEY: str = "change_this_to_a_secure_random_key_in_production"
    JWT_ALGORITHM: str = "HS256"
    JWT_ISSUER: str = "ecoplan-auth"
    JWT_AUDIENCE: str = "ecoplan-app"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    REFRESH_COOKIE_NAME: str = "ecoplan_refresh"
    REFRESH_COOKIE_PATH: str = "/api/v1/auth"
    REFRESH_COOKIE_SAMESITE: str = "lax"
    REFRESH_COOKIE_SECURE: bool = False
    TOKEN_ENCRYPTION_KEY: str = "0123456789abcdef0123456789abcdef"  # 32-byte AES-256 key for grace window
    BOOTSTRAP_SECRET_KEY: str = "change_this_to_a_secure_bootstrap_key_in_production"
    INVITATION_EXPIRE_DAYS: int = 7
    AUDIT_LOG_RETENTION_DAYS: int = 365
    LOGIN_RATE_LIMIT_DELAY_SECONDS: float = 1.0
    LOGIN_RATE_LIMIT_MAX_ATTEMPTS: int = 5
    LOGIN_LOCKOUT_MINUTES: int = 15
    ALLOWED_ORIGINS: Union[List[str], str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
    ]

    # Database: PostgreSQL
    DATABASE_URL: str = "postgresql://postgres:postgres@localhost:5432/sustainable_events"

    @field_validator("ALLOWED_ORIGINS", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: Union[str, List[str]]) -> List[str]:
        if isinstance(v, str) and not v.startswith("["):
            return [i.strip() for i in v.split(",") if i.strip()]
        elif isinstance(v, list):
            return v
        return []

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )


settings = Settings()
