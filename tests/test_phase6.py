"""Negative security regression cases for the portfolio remediation."""
import hashlib
import io
import secrets
import time
from types import SimpleNamespace

import pytest
from pypdf import PdfWriter, get_configuration
from sqlalchemy import delete, update

import app as application
from auth import login_account_key
from db import AuthSession, Summary, db
from services.documents import extract_text_from_file
from test_security import app, client, login, post, signup, token


@pytest.mark.parametrize("change", ["revoke", "expire"])
def test_session_rechecked_after_inference(app, client, monkeypatch, change):
    assert signup(client).status_code == 302

    def infer(_text):
        if change == "revoke":
            db.session.execute(delete(AuthSession))
        else:
            db.session.execute(update(AuthSession).values(expires_at=int(time.time()) - 1))
        db.session.commit()
        return "Synthetic summary"

    monkeypatch.setattr(application, "summarize_text", infer)
    response = post(client, "/summarize", {"text": "Synthetic input", "save_summary": "yes"})
    assert response.status_code == 403
    assert b"session expired or was revoked" in response.data
    with app.app_context():
        assert Summary.query.count() == 0


def test_signed_cookie_owner_mismatch_cannot_revoke_other_session(app, client):
    assert signup(client).status_code == 302
    other = app.test_client()
    assert signup(other, "other@example.com").status_code == 302
    with other.session_transaction() as state:
        other_id = state["user_id"]
    with client.session_transaction() as state:
        state["user_id"] = other_id
    assert client.get("/dashboard").status_code == 302
    assert other.get("/dashboard").status_code == 200
    with app.app_context():
        assert AuthSession.query.count() == 2


@pytest.mark.parametrize("invalid", ["", "a" * 43 + "!", "é" * 43, 42])
def test_malformed_signed_token_rejected(client, invalid):
    signup(client)
    with client.session_transaction() as state:
        state["auth_token"] = invalid
    assert client.get("/dashboard").status_code == 302


def test_tampered_cookie_rejected(app, client):
    signup(client)
    name = app.config["SESSION_COOKIE_NAME"]
    value = client.get_cookie(name).value
    parts = value.split(".")
    parts[-1] = ("A" if parts[-1][0] != "A" else "B") + parts[-1][1:]
    client.set_cookie(name, ".".join(parts))
    assert client.get("/dashboard").status_code == 302


def test_csrf_token_bound_to_browser_session(app, client):
    csrf = token(client, "/summarize")
    other = app.test_client()
    token(other, "/summarize")
    assert other.post("/summarize", data={"csrf_token": csrf, "text": "Synthetic"}).status_code == 400


def test_account_key_is_keyed_and_normalized(app):
    with app.test_request_context("/login", method="POST", data={"email": " Test@EXAMPLE.COM "}):
        first = login_account_key()
    with app.test_request_context("/login", method="POST", data={"email": "test@example.com"}):
        assert first == login_account_key()
        assert first != hashlib.sha256(b"test@example.com").hexdigest()


def test_forwarded_ip_does_not_bypass_limiter(client):
    for i in range(3):
        assert post(client, "/summarize", {"text": "Synthetic"},
                    headers={"X-Forwarded-For": f"192.0.2.{i+1}"}).status_code == 200
    assert post(client, "/summarize", {"text": "Synthetic"},
                headers={"X-Forwarded-For": "192.0.2.99"}).status_code == 429


@pytest.mark.parametrize("uri", ["memory://", "memcached://localhost", "file:///tmp/limiter", ""])
def test_production_requires_redis(uri):
    with pytest.raises(RuntimeError, match="shared rate-limiter"):
        application.create_app({"SECRET_KEY": secrets.token_urlsafe(48), "SHORTEX_ENV": "production",
                                "RATELIMIT_STORAGE_URI": uri})


def test_production_overrides_fail_open_settings(tmp_path):
    prod = application.create_app({
        "SECRET_KEY": secrets.token_urlsafe(48), "SHORTEX_ENV": "production",
        "SQLALCHEMY_DATABASE_URI": "sqlite:///" + str(tmp_path / "prod.db"),
        "RATELIMIT_STORAGE_URI": "redis://localhost:6379/0",
        "RATELIMIT_SWALLOW_ERRORS": True, "RATELIMIT_IN_MEMORY_FALLBACK_ENABLED": True,
        "RATELIMIT_IN_MEMORY_FALLBACK": ["1/minute"], "SESSION_COOKIE_DOMAIN": ".example.com",
        "WTF_CSRF_METHODS": set(),
    })
    assert prod.config["RATELIMIT_SWALLOW_ERRORS"] is False
    assert prod.config["RATELIMIT_IN_MEMORY_FALLBACK_ENABLED"] is False
    assert prod.config["RATELIMIT_IN_MEMORY_FALLBACK"] == []
    assert prod.config["SESSION_COOKIE_DOMAIN"] is None
    assert "POST" in prod.config["WTF_CSRF_METHODS"]


def test_encrypted_pdf_rejected(client):
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.encrypt("synthetic-password")
    buf = io.BytesIO()
    writer.write(buf)
    buf.seek(0)
    assert post(client, "/summarize", {"file": (buf, "encrypted.pdf")}).status_code == 400


def test_pdf_parser_resource_configuration_is_scoped(app, monkeypatch):
    import pypdf
    baseline = get_configuration()
    observed = []

    def reader(*args, **kwargs):
        config = get_configuration()
        observed.append(config)
        assert config.zlib_maximum_output_length == 8 * 1024**2
        assert config.stream_decoding_work_maximum_length == 16 * 1024**2
        assert config.page_tree_maximum_depth == 32
        assert config.jbig2dec_binary is None
        return SimpleNamespace(is_encrypted=False, pages=[SimpleNamespace(extract_text=lambda: "Synthetic")])

    monkeypatch.setattr(pypdf, "PdfReader", reader)
    assert extract_text_from_file(SimpleNamespace(filename="ok.pdf", stream=io.BytesIO(b"%PDF-1.7")), app.config) == "Synthetic"
    assert observed and get_configuration() == baseline


def test_filename_never_used_as_path(client, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    response = post(client, "/summarize", {"file": (io.BytesIO(b"Synthetic text"), "../../outside.txt")})
    assert response.status_code == 200
    assert not (tmp_path.parent.parent / "outside.txt").exists()
    assert not list(tmp_path.rglob("*.txt"))


def test_injection_shaped_history_search_is_literal(app, client):
    signup(client)
    post(client, "/summarize", {"text": "Synthetic", "save_summary": "yes"})
    response = post(client, "/dashboard", {"search": "' OR 1=1 --"})
    assert response.status_code == 200
    assert b"Synthetic summary" not in response.data
    with app.app_context():
        assert Summary.query.count() == 1


def test_pdf_diagnostics_not_forwarded_to_app_logs(client, monkeypatch):
    import logging
    import pypdf

    def fail(*args, **kwargs):
        logging.getLogger("pypdf._reader").warning("synthetic-sensitive-document-fragment")
        raise RuntimeError("synthetic-sensitive-document-fragment")

    monkeypatch.setattr(pypdf, "PdfReader", fail)
    captured = io.StringIO()
    handler = logging.StreamHandler(captured)
    root = logging.getLogger()
    root.addHandler(handler)
    try:
        response = post(client, "/summarize", {"file": (io.BytesIO(b"%PDF-1.7"), "test.pdf")})
    finally:
        root.removeHandler(handler)
    assert response.status_code == 400
    assert b"synthetic-sensitive-document-fragment" not in response.data
    assert "synthetic-sensitive-document-fragment" not in captured.getvalue()


def test_compressed_pdf_exceeding_parser_budget_rejected(client):
    from pypdf.generic import DecodedStreamObject, NameObject

    writer = PdfWriter()
    page = writer.add_blank_page(width=100, height=100)
    stream = DecodedStreamObject()
    stream.set_data(b" " * (9 * 1024**2))
    page[NameObject("/Contents")] = writer._add_object(stream.flate_encode())
    buf = io.BytesIO()
    writer.write(buf)
    assert buf.tell() < 5 * 1024**2
    buf.seek(0)
    assert post(client, "/summarize", {"file": (buf, "compressed.pdf")}).status_code == 400
