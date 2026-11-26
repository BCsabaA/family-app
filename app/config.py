"""Application configuration profiles."""
import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent

class Config:
    """Base configuration."""

    APP_NAME = "family-app"
    APP_VERSION = "9.8.1"
    EXPIRY_ALERT_DAYS = int(os.getenv("EXPIRY_ALERT_DAYS", "14"))
    BABEL_DEFAULT_LOCALE = "en"
    BABEL_SUPPORTED_LOCALES = ["en", "hu"]
    BABEL_TRANSLATION_DIRECTORIES = str(BASE_DIR / "app" / "translations")
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-insecure-secret-key-change-me")
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_DATABASE_URI = os.getenv(
        "DATABASE_URL",
        "postgresql+psycopg2://postgres:postgres@localhost:5432/family_app",
    )
    # Prevent stale/dropped PostgreSQL connections from causing 500 errors across Gunicorn workers
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,
        "pool_recycle": 300,
    }
    INITIAL_ADMIN_USER = os.getenv("INITIAL_ADMIN_USER", "admin")
    INITIAL_ADMIN_PASSWORD = os.getenv("INITIAL_ADMIN_PASSWORD", "changeme123")
    NOTES_STORAGE_DIR = os.getenv("NOTES_STORAGE_DIR", str(BASE_DIR / "data" / "notes"))
    ATTACHMENTS_STORAGE_DIR = os.getenv(
    "ATTACHMENTS_STORAGE_DIR",
    str(BASE_DIR / "instance" / "attachments"),
    )
    DOCUMENTS_STORAGE_DIR = os.getenv(
        "DOCUMENTS_STORAGE_DIR",
        str(BASE_DIR / "instance" / "documents"),
    )

MAX_CONTENT_LENGTH = int(os.getenv("MAX_ATTACHMENT_BYTES", str(20 * 1024 * 1024)))  # 20 MB default



class DevelopmentConfig(Config):
    """Development configuration."""

    DEBUG = True


class TestingConfig(Config):
    """Testing configuration using in-memory SQLite by default."""

    TESTING = True
    WTF_CSRF_ENABLED = False
    SQLALCHEMY_DATABASE_URI = os.getenv(
        "TEST_DATABASE_URL",
        "sqlite:///:memory:",
    )
    NOTES_STORAGE_DIR = os.getenv("NOTES_STORAGE_DIR", str(BASE_DIR / "data" / "notes"))


class ProductionConfig(Config):
    """Production configuration."""

    DEBUG = False
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    NOTES_STORAGE_DIR = os.getenv("NOTES_STORAGE_DIR", str(BASE_DIR / "data" / "notes"))


config_by_name = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
    "default": DevelopmentConfig,
}
