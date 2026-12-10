from __future__ import annotations

import os
import socket
import sys
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

try:
    import dj_database_url
except ImportError:  # pragma: no cover - optional until dependencies are installed
    dj_database_url = None


BASE_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BASE_DIR.parent

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

load_dotenv(BASE_DIR / ".env")

SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "vortex-dev-secret-key")
DEBUG = os.getenv("DJANGO_DEBUG", "true").lower() == "true"
ALLOWED_HOSTS = [host.strip() for host in os.getenv("DJANGO_ALLOWED_HOSTS", "127.0.0.1,localhost").split(",") if host.strip()]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "corsheaders",
    "rest_framework",
    "assistant_api",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "vortex_backend.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    }
]

WSGI_APPLICATION = "vortex_backend.wsgi.application"
ASGI_APPLICATION = "vortex_backend.asgi.application"

def _can_reach_database_url(database_url: str, timeout: float = 1.2) -> bool:
    try:
        parsed = urlparse(database_url)
        host = parsed.hostname
        if not host:
            return False
        port = parsed.port or 5432
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
DB_FALLBACK_TO_SQLITE = os.getenv("VORTEX_DB_FALLBACK_TO_SQLITE", "true").lower() == "true"
ACTIVE_DB_BACKEND = "sqlite"
DB_FALLBACK_REASON = ""

if DATABASE_URL:
    if dj_database_url is None:
        raise RuntimeError("DATABASE_URL is set but dj-database-url is not installed.")
    if DB_FALLBACK_TO_SQLITE and not _can_reach_database_url(DATABASE_URL):
        DATABASES = {
            "default": {
                "ENGINE": "django.db.backends.sqlite3",
                "NAME": BASE_DIR / "db.sqlite3",
            }
        }
        ACTIVE_DB_BACKEND = "sqlite"
        DB_FALLBACK_REASON = "Configured remote database host is unreachable; using local SQLite."
    else:
        DATABASES = {
            "default": dj_database_url.parse(
                DATABASE_URL,
                conn_max_age=600,
                ssl_require=os.getenv("DATABASE_SSL_REQUIRE", "false").lower() == "true",
            )
        }
        ACTIVE_DB_BACKEND = "postgresql"
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }
    ACTIVE_DB_BACKEND = "sqlite"

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

CORS_ALLOW_ALL_ORIGINS = True

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ],
    "DEFAULT_PARSER_CLASSES": [
        "rest_framework.parsers.JSONParser",
    ],
}

VORTEX_OWNER_NAME = os.getenv("VORTEX_OWNER_NAME", "Varchasva")
VORTEX_LLM_PROVIDER = os.getenv("VORTEX_LLM_PROVIDER", "ollama").lower()
VORTEX_OLLAMA_BASE_URL = os.getenv("VORTEX_OLLAMA_BASE_URL", "http://localhost:11434")
VORTEX_OLLAMA_MODEL = os.getenv("VORTEX_OLLAMA_MODEL", "llama3.2:3b")
VORTEX_VISION_MODEL = os.getenv("VORTEX_VISION_MODEL", "")
VORTEX_OPENAI_API_KEY = os.getenv("VORTEX_OPENAI_API_KEY", "")
VORTEX_OPENAI_MODEL = os.getenv("VORTEX_OPENAI_MODEL", "gpt-4o-mini")
VORTEX_EMBEDDING_PROVIDER = os.getenv("VORTEX_EMBEDDING_PROVIDER", "sentence_transformers").lower()
VORTEX_EMBEDDING_MODEL = os.getenv(
    "VORTEX_EMBEDDING_MODEL",
    "sentence-transformers/all-MiniLM-L6-v2",
)
VORTEX_MEMORY_TOP_K = int(os.getenv("VORTEX_MEMORY_TOP_K", "5"))
VORTEX_MEMORY_MAX_CHARS = int(os.getenv("VORTEX_MEMORY_MAX_CHARS", "2400"))
VORTEX_TOOLS_ENABLED = os.getenv("VORTEX_TOOLS_ENABLED", "true").lower() == "true"
VORTEX_APP_CONTROL_ENABLED = os.getenv("VORTEX_APP_CONTROL_ENABLED", "true").lower() == "true"
VORTEX_DESKTOP_INPUT_ENABLED = os.getenv("VORTEX_DESKTOP_INPUT_ENABLED", "true").lower() == "true"
VORTEX_WINDOW_MANAGER_ENABLED = os.getenv("VORTEX_WINDOW_MANAGER_ENABLED", "true").lower() == "true"
VORTEX_BROWSER_AUTOMATION_ENABLED = os.getenv("VORTEX_BROWSER_AUTOMATION_ENABLED", "true").lower() == "true"
VORTEX_SCREEN_OBSERVER_ENABLED = os.getenv("VORTEX_SCREEN_OBSERVER_ENABLED", "true").lower() == "true"
VORTEX_MEETING_AGENT_ENABLED = os.getenv("VORTEX_MEETING_AGENT_ENABLED", "true").lower() == "true"
VORTEX_TOOL_TIMEOUT = int(os.getenv("VORTEX_TOOL_TIMEOUT", "12"))
VORTEX_WEB_SEARCH_TOP_K = int(os.getenv("VORTEX_WEB_SEARCH_TOP_K", "5"))
VORTEX_DEEP_SEARCH_TOP_K = int(os.getenv("VORTEX_DEEP_SEARCH_TOP_K", "3"))
VORTEX_STT_MODEL = os.getenv("VORTEX_STT_MODEL", "small")
VORTEX_WAKE_STT_MODEL = os.getenv("VORTEX_WAKE_STT_MODEL", "tiny")
VORTEX_STT_DEVICE = os.getenv("VORTEX_STT_DEVICE", "cpu")
VORTEX_STT_COMPUTE_TYPE = os.getenv("VORTEX_STT_COMPUTE_TYPE", "int8")
VORTEX_VOICE_GUARD_THRESHOLD = float(os.getenv("VORTEX_VOICE_GUARD_THRESHOLD", "0.62"))
VORTEX_WAKE_FOLLOWUP_SECONDS = float(os.getenv("VORTEX_WAKE_FOLLOWUP_SECONDS", "12.0"))

# Face recognition & 24/7 camera lock guardian
VORTEX_SECURITY_ENABLED = os.getenv("VORTEX_SECURITY_ENABLED", "true").lower() == "true"
VORTEX_LOCK_ON_STARTUP = os.getenv("VORTEX_LOCK_ON_STARTUP", "true").lower() == "true"
VORTEX_CAMERA_INDEX = int(os.getenv("VORTEX_CAMERA_INDEX", "0"))
VORTEX_FACE_MODELS_DIR = os.getenv("VORTEX_FACE_MODELS_DIR", "")
VORTEX_FACE_UNLOCK_THRESHOLD = float(os.getenv("VORTEX_FACE_UNLOCK_THRESHOLD", "0.48"))
VORTEX_FACE_KEEPALIVE_THRESHOLD = float(os.getenv("VORTEX_FACE_KEEPALIVE_THRESHOLD", "0.39"))
VORTEX_FACE_ABSENCE_LOCK_SECONDS = float(os.getenv("VORTEX_FACE_ABSENCE_LOCK_SECONDS", "8.0"))
VORTEX_FACE_INTRUDER_FRAMES = int(os.getenv("VORTEX_FACE_INTRUDER_FRAMES", "3"))
VORTEX_FACE_UNLOCK_FRAMES = int(os.getenv("VORTEX_FACE_UNLOCK_FRAMES", "2"))
