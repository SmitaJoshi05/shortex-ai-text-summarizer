import os
import logging
import threading
from pathlib import Path

from flask import Flask, current_app
from werkzeug.middleware.proxy_fix import ProxyFix

from auth import auth_bp, register_reset_command
from config import configure
from db import init_db
from errors import register_handlers
from routes import create_summary_blueprint
from model import create_summarizer
from services.model_commands import register_model_commands
from security import csrf, current_user, limiter
from services.history import register_retention_command
from services.health import register_health_routes

# Process-wide guard also bounds document parsing before generation.
inference_slot = threading.BoundedSemaphore(1)


def summarize_text(text, length="medium"):
    return current_app.extensions["shortex_summarizer"].summarize(text, length=length)


class PrivacyFlask(Flask):
    def log_exception(self, exc_info):
        # Flask normally logs exception messages and tracebacks. Those may contain
        # source text or identifiers from downstream libraries.
        self.logger.error("Unhandled request failure")


def create_app(config=None):
    app = PrivacyFlask(__name__)
    configure(app, config)
    if app.config["SHORTEX_TRUST_PROXY"] == "1":
        # Only enable behind exactly one trusted proxy on an isolated network.
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)
    # Parser diagnostics may contain fragments of user documents. Keep raw
    # third-party PDF diagnostics out of application log aggregation.
    pdf_logger = logging.getLogger("pypdf")
    pdf_logger.propagate = False
    if not any(isinstance(handler, logging.NullHandler) for handler in pdf_logger.handlers):
        pdf_logger.addHandler(logging.NullHandler())
    os.makedirs(app.instance_path, exist_ok=True)
    init_db(app)
    app.extensions["shortex_summarizer"] = create_summarizer(
        Path(app.config["MODEL_CACHE_DIR"]), app.config["INFERENCE_SETTINGS"]
    )
    csrf.init_app(app)
    limiter.init_app(app)
    app.register_blueprint(auth_bp)
    app.register_blueprint(create_summary_blueprint(lambda text, length="medium": summarize_text(text) if length == "medium"
                                                          else summarize_text(text, length=length), inference_slot))
    register_reset_command(app)
    register_retention_command(app)
    register_model_commands(app)
    register_handlers(app)
    register_health_routes(app)
    app.context_processor(lambda: {"signed_in": current_user() is not None})
    return app


if __name__ == "__main__":
    create_app().run(debug=False)
