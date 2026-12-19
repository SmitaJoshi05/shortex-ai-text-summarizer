import io
import os
import threading
from datetime import timedelta

from dotenv import load_dotenv
from flask import Flask, redirect, render_template, request, url_for
from flask_wtf.csrf import CSRFError
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.exceptions import HTTPException

from auth import auth_bp, register_reset_command
from db import Summary, db, init_db
from security import csrf, current_user, limiter

# Import model lazily to avoid eager downloads on web startup. Phase 4 will
# replace this with a dedicated bounded inference service.
inference_slot = threading.BoundedSemaphore(1)


def summarize_text(text):
    from model import summarize_text as run_model
    return run_model(text)


def valid_secret(value):
    return (
        isinstance(value, str)
        and len(value) >= 32
        and len(set(value)) >= 12
        and not any(marker in value.lower() for marker in ("placeholder", "change-me", "changeme", "your-secret", "replace-me"))
    )


def create_app(config=None):
    load_dotenv()
    app = Flask(__name__)
    env = os.getenv("SHORTEX_ENV", "development")
    app.config.update(
        SHORTEX_ENV=env,
        SECRET_KEY=os.getenv("SHORTEX_SECRET_KEY"),
        SQLALCHEMY_DATABASE_URI=os.getenv("SHORTEX_DATABASE_URI") or "sqlite:///users.db",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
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
        RATELIMIT_HEADERS_ENABLED=True,
        RATELIMIT_SWALLOW_ERRORS=False,
        DEBUG=False,
    )
    if config:
        app.config.update(config)
    if not valid_secret(app.config["SECRET_KEY"]):
        raise RuntimeError("Set SHORTEX_SECRET_KEY to a unique randomly generated secret (at least 32 characters).")
    if app.config["SHORTEX_ENV"] not in {"development", "testing", "production"}:
        raise RuntimeError("Invalid SHORTEX_ENV.")
    if app.config["SHORTEX_ENV"] == "production":
        app.config.update(DEBUG=False, SESSION_COOKIE_SECURE=True, SESSION_COOKIE_HTTPONLY=True,
                          SESSION_COOKIE_SAMESITE="Lax", WTF_CSRF_ENABLED=True,
                          WTF_CSRF_SSL_STRICT=True, WTF_CSRF_CHECK_DEFAULT=True)
        if not app.config["RATELIMIT_STORAGE_URI"] or app.config["RATELIMIT_STORAGE_URI"].startswith("memory"):
            raise RuntimeError("Production requires shared rate-limiter storage, such as Redis.")
        if app.config.get("TESTING") or not app.config.get("RATELIMIT_ENABLED", True):
            raise RuntimeError("Production must enable rate limiting and disable testing mode.")
    os.makedirs(app.instance_path, exist_ok=True)
    init_db(app)
    csrf.init_app(app)
    limiter.init_app(app)
    app.register_blueprint(auth_bp)
    register_reset_command(app)
    app.context_processor(lambda: {"signed_in": current_user() is not None})

    @app.after_request
    def security_headers(response):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; "
            "font-src 'self'; object-src 'none'; base-uri 'none'; "
            "form-action 'self'; frame-ancestors 'none'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        if app.config["SHORTEX_ENV"] == "production":
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    @app.errorhandler(CSRFError)
    def csrf_error(_error):
        return render_template("error.html", message="Form expired or invalid. Reload the page and try again."), 400

    @app.errorhandler(SQLAlchemyError)
    def database_error(_error):
        db.session.rollback()
        app.logger.warning("Database operation failed")
        return "A database operation failed. Please try again.", 503

    @app.errorhandler(HTTPException)
    def handle_http_error(error):
        messages = {400: "Invalid request.", 404: "Page not found.", 405: "Method not allowed.",
                    413: "Request is too large.", 429: "Too many requests. Try again later.",
                    503: "Service is temporarily unavailable."}
        # Preserve protocol headers such as Allow and Retry-After from the original exception.
        response = error.get_response()
        response.set_data(render_template("error.html", message=messages.get(error.code, "Request could not be completed.")))
        response.content_type = "text/html; charset=utf-8"
        return response

    @app.errorhandler(500)
    def internal_error(_error):
        return "An unexpected error occurred. Please try again.", 500

    @app.get("/")
    def landing():
        return render_template("landing.html")

    @app.get("/dashboard")
    def dashboard():
        user = current_user()
        if user is None:
            return redirect(url_for("auth.login"))
        summaries = Summary.query.filter_by(user_id=user.id).all()
        return render_template("dashboard.html", summaries=summaries)

    @app.post("/delete_summary/<int:summary_id>")
    def delete_summary(summary_id):
        user = current_user()
        if user is None:
            return redirect(url_for("auth.login"))
        summary = Summary.query.filter_by(id=summary_id, user_id=user.id).first_or_404()
        db.session.delete(summary)
        db.session.commit()
        return redirect(url_for("dashboard"))

    @app.route("/summarize", methods=["GET", "POST"])
    @limiter.limit("3 per minute; 20 per hour", methods=["POST"])
    def summarize():
        if request.method == "GET":
            return render_template("summarizer.html")
        text = request.form.get("text", "")
        uploaded = request.files.get("file")
        try:
            if uploaded and uploaded.filename:
                text = extract_text_from_file(uploaded, app.config)
            if not text.strip():
                raise ValueError("Enter text or upload a non-empty document.")
            if len(text) > app.config["MAX_TEXT_CHARS"]:
                raise ValueError("Document exceeds the text limit.")
        except ValueError as exc:
            return render_template("summarizer.html", error=str(exc)), 400
        if not inference_slot.acquire(blocking=False):
            return render_template("summarizer.html", error="Summarization is busy. Try again shortly."), 503
        try:
            summary = summarize_text(text)
        except Exception:
            # Never emit raw model exception content or original text into client errors/logs.
            app.logger.warning("Summarization failed")
            return render_template("summarizer.html", error="Summarization failed. Please try again."), 503
        finally:
            inference_slot.release()
        user = current_user()
        if user is not None:
            db.session.add(Summary(user_id=user.id, text=text, summary=summary))
            db.session.commit()
        return render_template("summarizer.html", summary=summary, original=text)

    return app


class DocumentValidationError(ValueError):
    pass


def extract_text_from_file(uploaded, config):
    filename = uploaded.filename or ""
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if extension not in {"txt", "pdf"}:
        raise ValueError("Only TXT and PDF files are supported.")
    data = uploaded.stream.read(config["MAX_UPLOAD_BYTES"] + 1)
    if not data or len(data) > config["MAX_UPLOAD_BYTES"]:
        raise ValueError("File is empty or exceeds the upload limit.")
    if extension == "txt":
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ValueError("TXT documents must use UTF-8 encoding.") from None
        if any(ord(char) < 32 and char not in "\t\r\n" for char in text):
            raise ValueError("TXT file contains unsupported binary content.")
        return text
    if not data.startswith(b"%PDF-"):
        raise ValueError("The uploaded file is not a valid PDF.")
    from pypdf import PdfReader
    try:
        reader = PdfReader(io.BytesIO(data), strict=True)
        if reader.is_encrypted or len(reader.pages) > config["MAX_PDF_PAGES"]:
            raise DocumentValidationError("Encrypted PDFs and PDFs exceeding the page limit are not supported.")
        parts, total = [], 0
        for page in reader.pages:
            part = page.extract_text() or ""
            total += len(part) + 1
            if total > config["MAX_TEXT_CHARS"]:
                raise DocumentValidationError("Document exceeds the text limit.")
            parts.append(part)
        return "\n".join(parts)
    except DocumentValidationError:
        raise
    except Exception:
        raise ValueError("Unable to read the PDF document.") from None


if __name__ == "__main__":
    create_app().run(debug=False)
