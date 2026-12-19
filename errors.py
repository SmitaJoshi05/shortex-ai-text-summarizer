from flask import render_template, request
from flask_wtf.csrf import CSRFError
from sqlalchemy.exc import SQLAlchemyError
from redis.exceptions import RedisError
from limits.errors import StorageError
from werkzeug.exceptions import HTTPException, SecurityError
from db import db


def register_handlers(app):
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

    @app.errorhandler(SecurityError)
    def invalid_host(_error):
        # Routing may be unavailable for a rejected Host header. Do not render
        # templates or call url_for using the untrusted request.
        return "Invalid request.", 400

    @app.errorhandler(CSRFError)
    def csrf_error(_error):
        return render_template("error.html", message="Form expired or invalid. Reload the page and try again."), 400

    @app.errorhandler(RedisError)
    @app.errorhandler(StorageError)
    def rate_limit_storage_error(_error):
        app.logger.warning("Rate limit storage unavailable")
        return "Service is temporarily unavailable. Please try again.", 503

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

