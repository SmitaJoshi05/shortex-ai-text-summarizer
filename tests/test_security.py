import io
import re
import secrets
import time

import pytest
from pypdf import PdfWriter
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.security import generate_password_hash

import app as application
from auth import hasher
from db import AuthSession, Summary, User, db
from security import limiter


PASSWORD = "synthetic-test-password"


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(application, "summarize_text", lambda text: "Synthetic summary")
    app = application.create_app({
        "TESTING": True, "SHORTEX_ENV": "testing",
        "SECRET_KEY": secrets.token_urlsafe(48),
        "SQLALCHEMY_DATABASE_URI": "sqlite:///" + str(tmp_path / "test.db"),
        "RATELIMIT_STORAGE_URI": "memory://",
    })
    with app.app_context():
        limiter.reset()
    yield app
    with app.app_context():
        limiter.reset()
        db.session.remove()


@pytest.fixture
def client(app):
    return app.test_client()


def token(client, path):
    response = client.get(path)
    assert response.status_code == 200
    return re.search(rb'name="csrf_token" value="([^"]+)"', response.data).group(1).decode()


def post(client, path, data=None, csrf_path=None, **kwargs):
    payload = dict(data or {})
    payload["csrf_token"] = token(client, csrf_path or path)
    return client.post(path, data=payload, **kwargs)


def signup(client, email="test-a@example.com"):
    return post(client, "/signup", {"email": email, "password": PASSWORD})


def login(client, email="test-a@example.com", password=PASSWORD):
    return post(client, "/login", {"email": email, "password": password})


def test_registration_hash_and_normalization(app, client):
    assert signup(client, "Test-A@EXAMPLE.COM").status_code == 302
    with app.app_context():
        user = User.query.one()
        assert user.email == "test-a@example.com"
        assert user.password.startswith("$argon2id$")
        assert hasher.verify(user.password, PASSWORD)
        assert AuthSession.query.count() == 1
    assert client.get("/dashboard").status_code == 200


def test_auth_routes_unique(app):
    for path in ("/signup", "/login", "/logout"):
        assert len([rule for rule in app.url_map.iter_rules() if rule.rule == path]) == 1


def test_invalid_and_duplicate_registration(app, client):
    assert post(client, "/signup", {"email": "invalid", "password": PASSWORD}).status_code == 400
    assert post(client, "/signup", {"email": "test-a@example.com", "password": "short"}).status_code == 400
    assert signup(client).status_code == 302
    assert signup(client, "TEST-A@example.com").status_code == 400
    with app.app_context():
        assert User.query.count() == 1


def test_login_logout_and_replay(app, client):
    signup(client)
    cookie_name = app.config["SESSION_COOKIE_NAME"]
    old_cookie = client.get_cookie(cookie_name).value
    assert post(client, "/logout", csrf_path="/dashboard").status_code == 302
    replay = app.test_client()
    replay.set_cookie(cookie_name, old_cookie)
    assert replay.get("/dashboard").status_code == 302
    assert client.get("/dashboard").status_code == 302
    assert login(client).status_code == 302
    assert client.get_cookie(cookie_name).value != old_cookie
    assert client.get("/dashboard").status_code == 200


def test_invalid_login_generic(client):
    signup(client)
    existing = login(client, password="wrong-password")
    missing = login(client, email="not-found@example.com", password="wrong-password")
    assert existing.status_code == missing.status_code == 401
    assert b"Invalid email or password." in existing.data
    assert b"Invalid email or password." in missing.data


def test_legacy_hash_migrates_and_plaintext_rejected(app, client):
    with app.app_context():
        db.session.add_all([User(email="hash@example.com", password=generate_password_hash(PASSWORD)),
                            User(email="legacy@example.com", password=PASSWORD)])
        db.session.commit()
    assert login(client, "legacy@example.com").status_code == 401
    assert login(client, "hash@example.com").status_code == 302
    with app.app_context():
        user = User.query.filter_by(email="hash@example.com").one()
        assert user.password.startswith("$argon2id$")


def test_legacy_reset_command(app, client):
    with app.app_context():
        db.session.add(User(email="legacy@example.com", password=PASSWORD))
        db.session.commit()
    runner = app.test_cli_runner()
    result = runner.invoke(args=["reset-password", "--email", "legacy@example.com"],
                           input=PASSWORD + "\n" + PASSWORD + "\n")
    assert result.exit_code == 0
    assert login(client, "legacy@example.com").status_code == 302


def test_session_expires(app, client):
    signup(client)
    with app.app_context():
        state = AuthSession.query.one()
        state.expires_at = int(time.time()) - 1
        db.session.commit()
    assert client.get("/dashboard").status_code == 302


def test_stale_account_rejected(app, client):
    signup(client)
    with app.app_context():
        db.session.delete(User.query.one())
        db.session.commit()
    assert client.get("/dashboard").status_code == 302


def test_login_clears_previous_session(app, client):
    signup(client)
    with client.session_transaction() as session:
        session["stale"] = True
        old_token = session["auth_token"]
    assert login(client).status_code == 302
    with client.session_transaction() as session:
        assert "stale" not in session
        assert old_token != session["auth_token"]
    with app.app_context():
        assert AuthSession.query.count() == 1


def test_unauthenticated_dashboard_redirect(client):
    response = client.get("/dashboard", follow_redirects=True)
    assert response.status_code == 200
    assert b"Log in" in response.data


@pytest.mark.parametrize("path", ["/signup", "/login", "/logout", "/summarize", "/delete_summary/1"])
def test_missing_csrf_rejected(client, path):
    assert client.post(path).status_code == 400


def test_invalid_csrf_rejected(client):
    token(client, "/login")
    assert client.post("/login", data={"csrf_token": "invalid"}).status_code == 400


def test_get_state_changes_forbidden(app, client):
    signup(client)
    post(client, "/summarize", {"text": "Synthetic input", "save_summary": "yes"})
    with app.app_context():
        sid = Summary.query.one().id
    assert client.get("/logout").status_code == 405
    assert client.get(f"/delete_summary/{sid}").status_code == 405
    with app.app_context():
        assert Summary.query.count() == 1


def test_owner_only_summary_access(app, client):
    signup(client)
    post(client, "/summarize", {"text": "Private synthetic input", "save_summary": "yes"})
    with app.app_context():
        sid = Summary.query.one().id
    other = app.test_client()
    signup(other, "test-b@example.com")
    assert b"Synthetic summary" not in other.get("/dashboard").data
    assert b"Synthetic summary" in client.get("/dashboard").data
    assert post(other, f"/delete_summary/{sid}", {"confirm": "yes"}, csrf_path="/dashboard").status_code == 404
    assert post(other, "/delete_summary/999999", {"confirm": "yes"}, csrf_path="/dashboard").status_code == 404
    assert post(client, f"/delete_summary/{sid}", {"confirm": "yes"}, csrf_path="/dashboard").status_code == 302
    with app.app_context():
        assert Summary.query.count() == 0


def test_guest_summary_not_saved(app, client):
    response = post(client, "/summarize", {"text": "Synthetic input"})
    assert response.status_code == 200
    assert b"Synthetic summary" in response.data
    with app.app_context():
        assert Summary.query.count() == 0


def test_upload_in_memory_uppercase_txt(client, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    response = post(client, "/summarize", {"file": (io.BytesIO(b"Synthetic input"), "test.TXT")})
    assert response.status_code == 200
    assert not list(tmp_path.glob("**/*.TXT"))
    assert not (tmp_path / "uploads").exists()


@pytest.mark.parametrize("name,data", [("test.exe", b"bad"), ("test.txt", b"\x00\xff"),
                                      ("test.pdf", b"not PDF"), ("test.pdf", b"%PDF-1.7\ninvalid"),
                                      ("test.txt", b"")])
def test_invalid_uploads(client, name, data):
    response = post(client, "/summarize", {"file": (io.BytesIO(data), name)})
    assert response.status_code == 400


def test_pdf_page_limit(app, client):
    app.config["MAX_PDF_PAGES"] = 1
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.add_blank_page(width=100, height=100)
    buf = io.BytesIO()
    writer.write(buf)
    buf.seek(0)
    assert post(client, "/summarize", {"file": (buf, "test.pdf")}).status_code == 400


def test_upload_and_text_limits(app, client):
    app.config.update(MAX_UPLOAD_BYTES=16, MAX_TEXT_CHARS=12)
    assert post(client, "/summarize", {"file": (io.BytesIO(b"x"*17), "test.txt")}).status_code == 400
    assert post(client, "/summarize", {"text": "x"*13}).status_code == 400


def test_request_limit(app, client):
    csrf = token(client, "/summarize")
    app.config["MAX_CONTENT_LENGTH"] = 256
    response = client.post("/summarize", data={"csrf_token": csrf, "text": "x"*1024})
    assert response.status_code == 413


def test_empty_input_and_inference_error(app, client, monkeypatch):
    assert post(client, "/summarize", {"text": " "}).status_code == 400
    def fail(_text):
        raise RuntimeError("synthetic-private-detail")
    monkeypatch.setattr(application, "summarize_text", fail)
    response = post(client, "/summarize", {"text": "valid"})
    assert response.status_code == 503
    assert b"synthetic-private-detail" not in response.data
    assert application.inference_slot.acquire(blocking=False)
    application.inference_slot.release()


def test_concurrency_limit(client):
    application.inference_slot.acquire()
    try:
        assert post(client, "/summarize", {"text": "valid"}).status_code == 503
    finally:
        application.inference_slot.release()


def test_login_rate_limit(client):
    for _ in range(5):
        assert login(client, password="wrong-password").status_code == 401
    assert login(client, password="wrong-password").status_code == 429


def test_inference_rate_limit(client):
    for _ in range(3):
        assert post(client, "/summarize", {"text": "valid"}).status_code == 200
    assert post(client, "/summarize", {"text": "valid"}).status_code == 429


def test_headers_and_cookie_flags(client):
    response = signup(client)
    assert response.headers["Content-Security-Policy"].find("script-src 'self'") >= 0
    assert "unsafe-inline" not in response.headers["Content-Security-Policy"]
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Cache-Control"] == "no-store"
    assert "HttpOnly" in response.headers["Set-Cookie"]
    assert "SameSite=Lax" in response.headers["Set-Cookie"]


def test_output_escaped(client):
    response = post(client, "/summarize", {"text": '</textarea><script>alert(1)</script>'})
    assert b"&lt;/textarea&gt;" in response.data
    assert b"<script>alert(1)</script>" not in response.data


def test_database_failure_sanitized(client, monkeypatch):
    def fail():
        raise SQLAlchemyError("synthetic-private-detail")
    monkeypatch.setattr(db.session, "commit", fail)
    response = signup(client)
    assert response.status_code == 503
    assert b"synthetic-private-detail" not in response.data


@pytest.mark.parametrize("secret", [None, "", "short", "x"*64, "placeholder-secret-with-many-characters"])
def test_invalid_secret_rejected(secret):
    with pytest.raises(RuntimeError):
        application.create_app({"SECRET_KEY": secret, "SHORTEX_ENV": "production"})


def test_production_rejects_in_memory_limiter():
    with pytest.raises(RuntimeError, match="shared rate-limiter"):
        application.create_app({"SECRET_KEY": secrets.token_urlsafe(48), "SHORTEX_ENV": "production",
                                "RATELIMIT_STORAGE_URI": "memory://"})


def test_production_settings(tmp_path):
    prod = application.create_app({
        "SECRET_KEY": secrets.token_urlsafe(48), "SHORTEX_ENV": "production",
        "SQLALCHEMY_DATABASE_URI": "sqlite:///" + str(tmp_path / "production.db"),
        "RATELIMIT_STORAGE_URI": "redis://localhost:6379/0",
        "DEBUG": True, "SESSION_COOKIE_SECURE": False, "WTF_CSRF_ENABLED": False,
    })
    assert prod.debug is False
    assert prod.config["SESSION_COOKIE_SECURE"] is True
    assert prod.config["WTF_CSRF_ENABLED"] is True
    assert prod.config["SESSION_COOKIE_SAMESITE"] == "Lax"


def test_https_csrf_same_origin(app):
    app.config["SESSION_COOKIE_SECURE"] = True
    client = app.test_client()
    response = client.get("/signup", base_url="https://localhost")
    assert response.headers["Referrer-Policy"] == "same-origin"
    assert "Secure" in response.headers["Set-Cookie"]
    csrf = re.search(rb'name="csrf_token" value="([^"]+)"', response.data).group(1).decode()
    payload = {"csrf_token": csrf, "email": "test-a@example.com", "password": PASSWORD}
    assert client.post("/signup", base_url="https://localhost", data=payload,
                       headers={"Referer": "https://other.example/"}).status_code == 400
    assert client.post("/signup", base_url="https://localhost", data=payload,
                       headers={"Referer": "https://localhost/signup"}).status_code == 302


def test_login_and_signup_get_are_read_only(app, client):
    assert client.get("/login").status_code == 200
    assert client.get("/signup").status_code == 200
    with app.app_context():
        assert User.query.count() == 0


def test_reset_revokes_active_sessions(app, client):
    signup(client)
    result = app.test_cli_runner().invoke(args=["reset-password", "--email", "test-a@example.com"],
                                          input="different-test-password\ndifferent-test-password\n")
    assert result.exit_code == 0
    assert client.get("/dashboard").status_code == 302
    assert login(client, password=PASSWORD).status_code == 401
    assert login(client, password="different-test-password").status_code == 302

