"""Settings for CYBER SAFE AKTOBE. Values come from environment variables or the .env file."""
import os
import tempfile
from datetime import timedelta

from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))

DEV_SECRET = "dev-change-me-in-production"


def _database_url():
    url = os.environ.get(
        "DATABASE_URL",
        "postgresql+psycopg2://postgres:postgres@localhost:5432/cyber_safe_aktobe",
    )
    # Heroku/Render style URLs start with postgres:// which SQLAlchemy no longer accepts.
    if url.startswith("postgres://"):
        url = "postgresql+psycopg2://" + url[len("postgres://"):]
    return url


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY") or DEV_SECRET
    SQLALCHEMY_DATABASE_URI = _database_url()
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}

    CONTENT_PATH = os.environ.get("CONTENT_PATH", os.path.join(BASE_DIR, "game_content.json"))
    DEFAULT_LANG = os.environ.get("DEFAULT_LANG", "ru")
    LANGUAGES = ("ru", "kk")

    # Public address of the site: printed in certificate QR codes.
    BASE_URL = os.environ.get("BASE_URL", "").rstrip("/")
    CERT_DIR = os.environ.get("CERT_DIR", os.path.join(BASE_DIR, "certificates"))
    CONSENT_VERSION = "2026-01"
    MAX_CONTENT_LENGTH = 2 * 1024 * 1024  # upload limit (CSV with schools)

    PERMANENT_SESSION_LIFETIME = timedelta(days=60)
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "0") == "1"

    WTF_CSRF_TIME_LIMIT = None  # lessons can stay open for a long time
    RATELIMIT_ENABLED = True
    RATELIMIT_STORAGE_URI = os.environ.get("RATELIMIT_STORAGE_URI", "memory://")

    # Audio files are long-lived; let browsers cache them.
    SEND_FILE_MAX_AGE_DEFAULT = timedelta(days=7)


class TestingConfig(Config):
    TESTING = True
    SECRET_KEY = "test"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SQLALCHEMY_ENGINE_OPTIONS = {}
    WTF_CSRF_ENABLED = False
    RATELIMIT_ENABLED = False
    CERT_DIR = tempfile.mkdtemp(prefix="csa_certs_")
    BASE_URL = "http://test.local"
