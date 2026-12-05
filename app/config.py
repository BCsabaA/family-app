"""Application configuration profiles."""
import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_INSECURE_SECRET_KEY = "dev-insecure-secret-key-change-me"


def _env_bool(name: str, default: str = "false") -> bool:
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes", "on")


class Config:
    """Base configuration."""

    APP_NAME = "family-app"
    APP_VERSION = "10.2.0"
    APP_ENV = "development"
    EXPIRY_ALERT_DAYS = int(os.getenv("EXPIRY_ALERT_DAYS", "14"))

    # Internationalization (Flask-Babel)
    BABEL_DEFAULT_LOCALE = "en"
    BABEL_SUPPORTED_LOCALES = ["en", "hu"]
    BABEL_TRANSLATION_DIRECTORIES = str(BASE_DIR / "app" / "translations")

    # Security & Reverse Proxy
    SECRET_KEY = os.getenv("SECRET_KEY", DEFAULT_INSECURE_SECRET_KEY)
    TRUST_PROXY = _env_bool("TRUST_PROXY", "false")
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    WTF_CSRF_TIME_LIMIT = int(os.getenv("WTF_CSRF_TIME_LIMIT", "14400"))

    # Database & Connection Pool Resilience
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_DATABASE_URI = os.getenv(
        "DATABASE_URL",
        "postgresql+psycopg2://family_user:family_password@localhost:5432/family_app",
    )
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,
        "pool_recycle": 300,
    }

    # Initial Admin Bootstrap
    INITIAL_ADMIN_USER = os.getenv("INITIAL_ADMIN_USER", "admin")
    INITIAL_ADMIN_PASSWORD = os.getenv("INITIAL_ADMIN_PASSWORD", "changeme123")

    # Persistent File Storage Paths
    NOTES_STORAGE_DIR = os.getenv("NOTES_STORAGE_DIR", str(BASE_DIR / "data" / "notes"))
    ATTACHMENTS_STORAGE_DIR = os.getenv(
        "ATTACHMENTS_STORAGE_DIR",
        str(BASE_DIR / "instance" / "attachments"),
    )
    DOCUMENTS_STORAGE_DIR = os.getenv(
        "DOCUMENTS_STORAGE_DIR",
        str(BASE_DIR / "instance" / "documents"),
    )

    # Request upload cap (256 MB default so full Backup ZIP imports succeed cleanly)
    MAX_CONTENT_LENGTH = int(os.getenv("MAX_UPLOAD_MB", "256")) * 1024 * 1024


class DevelopmentConfig(Config):
    """Development configuration."""

    APP_ENV = "development"
    DEBUG = True


class TestingConfig(Config):
    """Testing configuration using in-memory SQLite by default."""

    APP_ENV = "testing"
    TESTING = True
    WTF_CSRF_ENABLED = False
    SQLALCHEMY_DATABASE_URI = os.getenv("TEST_DATABASE_URL", "sqlite:///:memory:")


class ProductionConfig(Config):
    """Production configuration."""

    APP_ENV = "production"
    DEBUG = False
    SESSION_COOKIE_SECURE = _env_bool("SESSION_COOKIE_SECURE", "false")


config_by_name = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
    "default": DevelopmentConfig,
}
