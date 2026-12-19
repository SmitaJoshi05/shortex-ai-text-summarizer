"""Minimal liveness and dependency readiness without loading the model."""
from pathlib import Path

from sqlalchemy import text

from db import db
from model import MODEL_FILES, MODEL_ID, MODEL_REVISION
from security import limiter


def cached_snapshot_present(cache_dir):
    # Hugging Face's snapshot layout. This is only a presence check; the
    # inference adapter verifies all SHA-256 digests before deserialization.
    snapshot = Path(cache_dir) / ("models--" + MODEL_ID.replace("/", "--")) / "snapshots" / MODEL_REVISION
    return all((snapshot / filename).is_file() and (snapshot / filename).stat().st_size > 0
               for filename in MODEL_FILES)


def register_health_routes(app):
    @app.get("/healthz")
    @limiter.exempt
    def healthz():
        return {"status": "alive"}, 200

    @app.get("/readyz")
    @limiter.exempt
    def readyz():
        try:
            db.session.execute(text("SELECT 1"))
            if not limiter.storage.check() or not cached_snapshot_present(app.config["MODEL_CACHE_DIR"]):
                return {"status": "not ready"}, 503
        except Exception:
            # Keep dependency details and local paths out of public responses.
            return {"status": "not ready"}, 503
        finally:
            db.session.remove()
        return {"status": "ready"}, 200
