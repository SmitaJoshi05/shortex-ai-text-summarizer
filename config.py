import os
from datetime import timedelta
from pathlib import Path

from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError
from dotenv import load_dotenv
from services.inference import InferenceSettings

def valid_secret(value):
    return (
        isinstance(value, str)
        and len(value) >= 32
        and len(set(value)) >= 12
        and not any(marker in value.lower() for marker in ("placeholder", "change-me", "changeme", "your-secret", "replace-me"))
    )


def configured_secret():
    value = os.getenv("SHORTEX_SECRET_KEY")
    filename = os.getenv("SHORTEX_SECRET_KEY_FILE")
    if not filename:
        return value
    if value:
        raise RuntimeError("Configure either SECRET_KEY or SECRET_KEY_FILE, not both.")
    try:
        with Path(filename).open("r", encoding="utf-8") as stream:
            raw = stream.read(4097)
            if len(raw) > 4096:
                raise RuntimeError("Signing secret file is too large.")
            return raw.strip()
    except (OSError, UnicodeError):
        raise RuntimeError("Unable to read the configured signing secret.") from None


def configure(app, config=None):
    load_dotenv()
    env = os.getenv("SHORTEX_ENV", "development")
    app.config.update(
        SHORTEX_ENV=env,
        SECRET_KEY=configured_secret(),
        TRUSTED_HOSTS=[host.strip() for host in os.getenv("SHORTEX_TRUSTED_HOSTS", "localhost,127.0.0.1").split(",") if host.strip()] if env == "production" else None,
        SHORTEX_TRUST_PROXY=os.getenv("SHORTEX_TRUST_PROXY", "0"),
        SQLALCHEMY_DATABASE_URI=os.getenv("SHORTEX_DATABASE_URI") or "sqlite:///users.db",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SQLALCHEMY_ENGINE_OPTIONS={"hide_parameters": True},
        HISTORY_PAGE_SIZE=20,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=env == "production",
        SESSION_REFRESH_EACH_REQUEST=False,
        PERMANENT_SESSION_LIFETIME=timedelta(minutes=30),
        WTF_CSRF_TIME_LIMIT=1800,
        MAX_CONTENT_LENGTH=6 * 1024 * 1024,
        MAX_FORM_MEMORY_SIZE=256 * 1024,
        MAX_FORM_PARTS=12,
        MAX_UPLOAD_BYTES=5 * 1024 * 1024,
        MAX_TEXT_CHARS=50_000,
        MAX_PDF_PAGES=30,
        RATELIMIT_STORAGE_URI=os.getenv("SHORTEX_RATELIMIT_STORAGE_URI", "memory://"),
        RATELIMIT_KEY_PREFIX=os.getenv("SHORTEX_RATELIMIT_KEY_PREFIX", "shortex"),
        RATELIMIT_HEADERS_ENABLED=True,
        RATELIMIT_SWALLOW_ERRORS=False,
        RATELIMIT_IN_MEMORY_FALLBACK_ENABLED=False,
        DEBUG=False,
    )
    defaults = InferenceSettings()
    for field in defaults.__dataclass_fields__:
        key = "MODEL_" + field.upper()
        try:
            app.config[key] = int(os.getenv("SHORTEX_" + key, str(getattr(defaults, field))))
        except ValueError:
            raise RuntimeError(f"Invalid SHORTEX_{key}.") from None
    app.config["MODEL_CACHE_DIR"] = os.getenv("SHORTEX_MODEL_CACHE_DIR") or os.path.join(app.instance_path, "model_cache")
    if config:
        app.config.update(config)
    try:
        app.config["INFERENCE_SETTINGS"] = InferenceSettings(**{
            field: app.config["MODEL_" + field.upper()] for field in defaults.__dataclass_fields__
        })
    except ValueError as exc:
        raise RuntimeError(str(exc)) from None
    # Avoid interpolating private SQL bind values into exceptions.
    app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {
        **app.config["SQLALCHEMY_ENGINE_OPTIONS"], "hide_parameters": True
    }
    try:
        backend = make_url(app.config["SQLALCHEMY_DATABASE_URI"]).get_backend_name()
    except ArgumentError:
        raise RuntimeError("Invalid SHORTEX_DATABASE_URI.") from None
    if backend != "sqlite":
        raise RuntimeError("Phase 3 migrations support SQLite only.")
    if not valid_secret(app.config["SECRET_KEY"]):
        raise RuntimeError("Set SHORTEX_SECRET_KEY to a unique randomly generated secret (at least 32 characters).")
    if app.config["SHORTEX_ENV"] not in {"development", "testing", "production"}:
        raise RuntimeError("Invalid SHORTEX_ENV.")
    if app.config["SHORTEX_TRUST_PROXY"] not in {"0", "1"}:
        raise RuntimeError("SHORTEX_TRUST_PROXY must be 0 or 1.")
    if app.config["SHORTEX_ENV"] == "production":
        if app.config["TRUSTED_HOSTS"] is None:
            app.config["TRUSTED_HOSTS"] = ["localhost", "127.0.0.1"]
        hosts = app.config["TRUSTED_HOSTS"]
        if not isinstance(hosts, (list, tuple)) or not hosts or any(
            not isinstance(host, str) or not host or host.startswith(".")
            or any(c.isspace() or c in "*/," for c in host) for host in hosts
        ):
            raise RuntimeError("Production requires explicit trusted hosts.")
        app.config["RATELIMIT_STORAGE_OPTIONS"] = {
            **app.config.get("RATELIMIT_STORAGE_OPTIONS", {}),
            "socket_connect_timeout": 2, "socket_timeout": 2,
        }
        app.config.update(DEBUG=False, SESSION_COOKIE_SECURE=True, SESSION_COOKIE_HTTPONLY=True,
                          SESSION_COOKIE_SAMESITE="Lax", WTF_CSRF_ENABLED=True,
                          WTF_CSRF_SSL_STRICT=True, WTF_CSRF_CHECK_DEFAULT=True,
                          RATELIMIT_SWALLOW_ERRORS=False, RATELIMIT_IN_MEMORY_FALLBACK_ENABLED=False,
                          RATELIMIT_IN_MEMORY_FALLBACK=[], SESSION_COOKIE_DOMAIN=None,
                          SESSION_COOKIE_PATH="/", SESSION_REFRESH_EACH_REQUEST=False,
                          WTF_CSRF_METHODS={"POST", "PUT", "PATCH", "DELETE"})
        if not isinstance(app.config["RATELIMIT_STORAGE_URI"], str) or not app.config["RATELIMIT_STORAGE_URI"].startswith(("redis://", "rediss://")):
            raise RuntimeError("Production requires shared rate-limiter storage, such as Redis.")
        if app.config.get("TESTING") or not app.config.get("RATELIMIT_ENABLED", True):
            raise RuntimeError("Production must enable rate limiting and disable testing mode.")
