"""Phase 5 interface integration and privacy regressions."""
import hashlib
import html
import json
import re
import time

import pytest

import app as application
from db import Summary, User, db
from services.inference import InferenceSettings, Summarizer, length_cap
from services.presentation import describe_result
from test_security import app, client, post, signup
from test_inference import FakeBackend


def test_public_pages_semantic_and_local_assets(client):
    for path in ("/", "/login", "/signup", "/summarize"):
        response = client.get(path)
        assert response.status_code == 200
        assert b'Skip to content' in response.data
        assert b'id="main"' in response.data
        assert b'/static/css/styles.css' in response.data
        assert b'/static/js/app.js' in response.data
        assert "unsafe-inline" not in response.headers["Content-Security-Policy"]
        assert response.headers["Cache-Control"] == "no-store"
    assert client.get("/static/js/app.js").status_code == 200
    assert client.get("/static/css/styles.css").status_code == 200


@pytest.mark.parametrize("length,cap", [("short", 21), ("medium", 42), ("long", 64)])
def test_length_cap_is_enforced_in_final_generation(length, cap):
    class Recorder(FakeBackend):
        input_capacity = 512
        def generate(self, ids, remaining_seconds, *, max_new_tokens=None):
            self.calls.append(max_new_tokens if max_new_tokens is not None else 64)
            return "reduced summary"
    backend = Recorder()
    engine = Summarizer(lambda options: backend, InferenceSettings())
    engine.summarize("content", length=length)
    assert length_cap(64, length) == cap
    assert backend.calls == [cap]


def test_long_document_length_cap_only_applies_to_final_call():
    class Recorder(FakeBackend):
        input_capacity = 512
        def generate(self, ids, remaining_seconds, *, max_new_tokens=None):
            self.calls.append((len(ids), max_new_tokens if max_new_tokens is not None else 64))
            return "reduced summary"
    backend = Recorder()
    engine = Summarizer(lambda options: backend, InferenceSettings())
    engine.summarize("word " * 800, length="short")
    assert backend.calls == [(512,64),(288,64),(4,21)]


@pytest.mark.parametrize("length", ["short", "medium", "long"])
def test_web_length_choice_is_forwarded(client, monkeypatch, length):
    calls = []
    def fake(text, length="medium"):
        calls.append((text, length))
        return "summary"
    monkeypatch.setattr(application, "summarize_text", fake)
    response = post(client, "/summarize", {"text":"source text", "length":length})
    assert response.status_code == 200 and calls == [("source text",length)]
    assert f'name="length" value="{length}" checked'.encode() in response.data


def test_invalid_length_rejected_without_inference(client, monkeypatch):
    def fail(*args, **kwargs):
        pytest.fail("invalid length triggered inference")
    monkeypatch.setattr(application, "summarize_text", fail)
    response = post(client, "/summarize", {"text":"data", "length":"unlimited"})
    assert response.status_code == 400 and b"valid summary length" in response.data


def test_result_metrics_and_exact_utf8_export_payload(client, monkeypatch):
    source = "one two three"
    summary = 'Résumé\r\n</textarea><script>bad()</script>'
    monkeypatch.setattr(application, "summarize_text", lambda _: summary)
    response = post(client, "/summarize", {"text":source})
    assert response.status_code == 200
    assert hashlib.sha256(source.encode()).hexdigest().encode() in response.data
    assert hashlib.sha256(summary.encode()).hexdigest().encode() in response.data
    assert b"<script>bad()" not in response.data
    value = re.search(rb'data-export="([^"]+)"', response.data).group(1).decode()
    assert json.loads(html.unescape(value)) == summary
    assert b"Character increase" in response.data
    assert describe_result("a b c", "a")["reduction"] == 80


def seed(app):
    with app.app_context():
        first = User.query.filter_by(email="test-a@example.com").one()
        second = User.query.filter_by(email="test-b@example.com").one()
        now = int(time.time())
        items = [
            Summary(user_id=first.id, summary="Owner Alpha 100% literal", created_at=now),
            Summary(user_id=first.id, summary="Owner Beta", created_at=now-1),
            Summary(user_id=second.id, summary="PRIVATE Alpha", created_at=now),
            Summary(user_id=first.id, summary="EXPIRED Alpha", created_at=now-100, expires_at=now-1),
        ]
        db.session.add_all(items)
        db.session.commit()
        return [item.id for item in items]


def test_private_search_is_post_csrf_owner_scoped_and_literal(app, client):
    signup(client)
    other = app.test_client()
    signup(other, "test-b@example.com")
    seed(app)
    assert client.post("/dashboard", data={"search":"Alpha"}).status_code == 400
    response = post(client, "/dashboard", {"search":"ALPHA"}, csrf_path="/dashboard")
    assert response.status_code == 200
    assert b"Owner Alpha" in response.data
    assert b"Owner Beta" not in response.data and b"PRIVATE Alpha" not in response.data and b"EXPIRED Alpha" not in response.data
    assert b"search=ALPHA" not in response.data
    wildcard = post(client, "/dashboard", {"search":"%"}, csrf_path="/dashboard")
    assert b"Owner Alpha" in wildcard.data and b"Owner Beta" not in wildcard.data
    assert post(client, "/dashboard", {"search":"x"*101}, csrf_path="/dashboard").status_code == 400


def test_search_pagination_preserves_term(app, client):
    signup(client)
    other = app.test_client()
    signup(other, "test-b@example.com")
    seed(app)
    app.config["HISTORY_PAGE_SIZE"] = 1
    response = post(client, "/dashboard", {"search":"Owner", "page":"2", "order":"newest"}, csrf_path="/dashboard")
    assert response.status_code == 200
    assert b"Owner Beta" in response.data and b"Owner Alpha" not in response.data
    assert b'name="search" value="Owner"' in response.data
    assert b'Page 2 of 2' in response.data


def test_detail_and_attachment_block_cross_owner_and_expired(app, client):
    signup(client)
    other = app.test_client()
    signup(other,"test-b@example.com")
    a, b, c, expired = seed(app)
    for item in (c, expired, 999999):
        assert client.get(f"/history/{item}").status_code == 404
        assert client.get(f"/history/{item}/download").status_code == 404
    assert app.test_client().get(f"/history/{a}/download").status_code == 302
    detail = client.get(f"/history/{a}")
    assert b"Owner Alpha 100% literal" in detail.data
    response = client.get(f"/history/{a}/download")
    assert response.status_code == 200
    assert response.data == b"Owner Alpha 100% literal"
    assert response.headers["Content-Disposition"] == f"attachment; filename=shortex-summary-{a}.txt"
    assert response.headers["Cache-Control"] == "no-store"
    assert response.mimetype == "text/plain"


def test_single_delete_requires_confirmation(app, client):
    signup(client)
    other = app.test_client()
    signup(other,"test-b@example.com")
    a, b, c, expired = seed(app)
    assert post(client, f"/delete_summary/{a}", csrf_path="/dashboard").status_code == 400
    assert post(client, f"/delete_summary/{c}", {"confirm":"yes"}, csrf_path="/dashboard").status_code == 404
    assert post(client, f"/delete_summary/{a}", {"confirm":"yes"}, csrf_path="/dashboard").status_code == 302
    with app.app_context():
        assert db.session.get(Summary,a) is None
        assert db.session.get(Summary,c) is not None
