import io
import secrets
import sqlite3
import time

import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

import app as application
from db import AuthSession, Summary, User, db
from test_security import app, client, post, signup


def test_signed_in_default_does_not_save(app, client):
    signup(client)
    assert post(client, "/summarize", {"text": "private source"}).status_code == 200
    assert post(client, "/summarize", {"file": (io.BytesIO(b"private upload"), "doc.txt")}).status_code == 200
    with app.app_context():
        assert Summary.query.count() == 0


def test_opt_in_upload_stores_only_summary(app, client):
    signup(client)
    response = post(client, "/summarize", {
        "file": (io.BytesIO(b"private upload"), "doc.txt"), "save_summary": "yes", "retention": "90"
    })
    assert response.status_code == 200
    assert b"Summary saved" in response.data
    with app.app_context():
        row = Summary.query.one()
        assert row.text is None
        assert row.summary == "Synthetic summary"
        assert abs(row.created_at - int(time.time())) < 10
        assert row.expires_at - row.created_at == 90 * 86400


def test_invalid_retention_and_guest_save(app, client):
    assert post(client, "/summarize", {"text": "private", "save_summary": "yes"}).status_code == 400
    signup(client)
    assert post(client, "/summarize", {"text": "private", "save_summary": "yes", "retention": "0"}).status_code == 400
    with app.app_context():
        assert Summary.query.count() == 0


def test_history_pagination_sort_expiry_and_ownership(app, client):
    signup(client)
    other = app.test_client()
    signup(other, "other@example.com")
    app.config["HISTORY_PAGE_SIZE"] = 2
    now = int(time.time())
    with app.app_context():
        uid = User.query.filter_by(email="test-a@example.com").one().id
        other_id = User.query.filter_by(email="other@example.com").one().id
        db.session.add_all([
            Summary(user_id=uid, summary="first-visible", created_at=now-20),
            Summary(user_id=uid, summary="second-visible", created_at=now-10),
            Summary(user_id=uid, summary="third-visible", created_at=now),
            Summary(user_id=uid, summary="expired-hidden", created_at=now-100, expires_at=now-1),
            Summary(user_id=other_id, summary="other-hidden", created_at=now),
        ])
        db.session.commit()
    first = client.get("/dashboard").data
    assert b"third-visible" in first and b"second-visible" in first
    assert first.index(b"third-visible") < first.index(b"second-visible")
    assert all(value not in first for value in [b"first-visible", b"expired-hidden", b"other-hidden"])
    assert b"first-visible" in client.get("/dashboard?page=2").data
    assert b"first-visible" in client.get("/dashboard?order=oldest").data
    assert client.get("/dashboard?page=0").status_code == 400
    assert client.get("/dashboard?order=invalid").status_code == 400
    assert client.get("/dashboard?page=3").status_code == 404


def test_bulk_deletion_requires_confirmation_and_is_owner_scoped(app, client):
    signup(client)
    other = app.test_client()
    signup(other, "other@example.com")
    with app.app_context():
        for user in User.query.all():
            db.session.add(Summary(user_id=user.id, summary=user.email))
        db.session.commit()
    assert client.post("/delete_history").status_code == 400
    assert post(client, "/delete_history", csrf_path="/dashboard").status_code == 400
    assert post(client, "/delete_history", {"confirm": "yes"}, csrf_path="/dashboard").status_code == 302
    with app.app_context():
        assert Summary.query.one().summary == "other@example.com"


def test_retention_purge_excludes_legacy_and_unexpired(app, client):
    signup(client)
    now = int(time.time())
    with app.app_context():
        uid = User.query.one().id
        db.session.add_all([
            Summary(user_id=uid, summary="expired", created_at=now-200, expires_at=now-100),
            Summary(user_id=uid, summary="active", created_at=now, expires_at=now+100),
            Summary(user_id=uid, summary="legacy", text="old text"),
        ])
        db.session.commit()
    result = app.test_cli_runner().invoke(args=["purge-expired-summaries"])
    assert result.exit_code == 0
    assert "Purged 1" in result.output
    with app.app_context():
        assert {r.summary for r in Summary.query.all()} == {"active", "legacy"}


def test_rollback_on_history_write_failure(app, client, monkeypatch):
    signup(client)
    def fail():
        raise SQLAlchemyError("private source")
    with monkeypatch.context() as patch:
        patch.setattr(db.session, "commit", fail)
        response = post(client, "/summarize", {"text": "secret", "save_summary": "yes"})
        assert response.status_code == 503
        assert b"private source" not in response.data
    with app.app_context():
        assert Summary.query.count() == 0


def test_database_constraints_and_indexes(app):
    with app.app_context():
        assert db.session.execute(db.text("PRAGMA foreign_keys")).scalar() == 1
        assert {"ix_summary_owner_created", "ix_summary_expires_at"} <= {
            item["name"] for item in inspect(db.engine).get_indexes("summary")
        }
        db.session.add(Summary(user_id=999, summary="orphan"))
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()
        user = User(email="owner@example.com", password="test-hash")
        db.session.add(user)
        db.session.flush()
        db.session.add(Summary(user_id=user.id, summary="invalid date", created_at=10, expires_at=9))
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()


def make_legacy(path, orphan=False):
    with sqlite3.connect(path) as con:
        con.executescript("""
        CREATE TABLE user (id INTEGER PRIMARY KEY, email VARCHAR(100) NOT NULL UNIQUE,
                           password VARCHAR(200) NOT NULL);
        CREATE TABLE summary (id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES user(id),
                              text TEXT, summary TEXT);
        CREATE TABLE auth_session (token_digest VARCHAR(64) PRIMARY KEY,
                                 user_id INTEGER NOT NULL REFERENCES user(id), expires_at INTEGER NOT NULL);
        CREATE INDEX ix_auth_session_user_id ON auth_session(user_id);
        CREATE INDEX ix_auth_session_expires_at ON auth_session(expires_at);
        INSERT INTO user VALUES (1,'legacy@example.com','legacy-password');
        INSERT INTO auth_session VALUES ('legacy_digest',1,9876543210);
        """)
        con.execute("INSERT INTO summary VALUES (7, ?, 'legacy original', 'legacy result')", (99 if orphan else 1,))


def migration_config(path):
    return {"TESTING": True, "SHORTEX_ENV": "testing", "SECRET_KEY": secrets.token_urlsafe(48),
            "SQLALCHEMY_DATABASE_URI": "sqlite:///" + str(path), "RATELIMIT_STORAGE_URI": "memory://"}


def test_legacy_upgrade_preserves_data_and_is_idempotent(tmp_path):
    path = tmp_path / "legacy.db"
    make_legacy(path)
    for _ in range(2):
        instance = application.create_app(migration_config(path))
        with instance.app_context():
            row = Summary.query.one()
            assert (row.id, row.text, row.summary, row.created_at, row.expires_at) == (
                7, "legacy original", "legacy result", None, None)
            assert AuthSession.query.one().token_digest == "legacy_digest"
            assert User.query.one().password == "legacy-password"
            assert db.session.execute(db.text("SELECT version FROM shortex_schema_version")).scalar() == 1
            db.session.remove()
            db.engine.dispose()


def test_invalid_legacy_data_rolls_back_entire_migration(tmp_path):
    path = tmp_path / "invalid.db"
    make_legacy(path, orphan=True)
    with pytest.raises(RuntimeError, match="migration failed"):
        application.create_app(migration_config(path))
    with sqlite3.connect(path) as con:
        assert con.execute("SELECT * FROM summary").fetchone() == (7, 99, "legacy original", "legacy result")
        assert con.execute("SELECT * FROM auth_session").fetchone() == ("legacy_digest", 1, 9876543210)
        assert not con.execute("SELECT name FROM sqlite_master WHERE name LIKE '%phase2%' OR name='shortex_schema_version'").fetchall()
