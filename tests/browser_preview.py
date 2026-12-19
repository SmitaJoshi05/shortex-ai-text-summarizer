"""Local synthetic browser fixture. Never use as a deployment entry point."""
import secrets
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
from services.inference import InferenceResult


def mock_inference(text, length="medium"):
    return InferenceResult("The library installed solar panels and reduced electricity use. Staff reported the results to the council.", 80, 1, 1, 0.08)


if __name__ == "__main__":
    app.summarize_text = mock_inference
    with TemporaryDirectory(prefix="shortex-browser-") as directory:
        application = app.create_app({
            "TESTING": True, "SHORTEX_ENV": "testing", "SECRET_KEY": secrets.token_urlsafe(48),
            "SQLALCHEMY_DATABASE_URI": "sqlite:///" + str(Path(directory) / "preview.db"),
            "RATELIMIT_STORAGE_URI": "memory://", "RATELIMIT_ENABLED": False,
        })
        application.run(host="127.0.0.1", port=8765, debug=False)
