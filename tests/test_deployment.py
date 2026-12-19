"""Deployment, proxy and production dependency regression tests."""
import os
import re
import secrets
from pathlib import Path

import pytest
from flask import request
from redis import Redis

from app import create_app
from config import configured_secret
from model import MODEL_FILES, MODEL_ID, MODEL_REVISION
from security import limiter


def make_app(tmp_path, **overrides):
    options = {
        "SHORTEX_ENV": "production",
        "SECRET_KEY": secrets.token_urlsafe(48),
        "SQLALCHEMY_DATABASE_URI": "sqlite:///" + str(tmp_path / "prod.db"),
        "MODEL_CACHE_DIR": str(tmp_path / "cache"),
        "RATELIMIT_STORAGE_URI": "redis://127.0.0.1:1/0",
        "RATELIMIT_KEY_PREFIX": secrets.token_hex(16),
    }
    options.update(overrides)
    return create_app(options)


def test_signing_secret_file(monkeypatch, tmp_path):
    secret = secrets.token_urlsafe(48)
    path = tmp_path / "secret"
    path.write_text(secret + "\n")
    monkeypatch.delenv("SHORTEX_SECRET_KEY", raising=False)
    monkeypatch.setenv("SHORTEX_SECRET_KEY_FILE", str(path))
    assert configured_secret() == secret
    monkeypatch.setenv("SHORTEX_SECRET_KEY", secret)
    with pytest.raises(RuntimeError, match="not both"):
        configured_secret()
    monkeypatch.delenv("SHORTEX_SECRET_KEY")
    path.unlink()
    with pytest.raises(RuntimeError, match="Unable to read"):
        configured_secret()


def test_secret_file_size_limit(monkeypatch, tmp_path):
    path = tmp_path / "secret"
    path.write_text("x" * 4097)
    monkeypatch.delenv("SHORTEX_SECRET_KEY", raising=False)
    monkeypatch.setenv("SHORTEX_SECRET_KEY_FILE", str(path))
    with pytest.raises(RuntimeError, match="too large"):
        configured_secret()


def test_live_does_not_depend_on_redis_or_model(tmp_path):
    app = make_app(tmp_path)
    response = app.test_client().get("/healthz")
    assert response.status_code == 200 and response.json == {"status": "alive"}
    assert response.headers["Cache-Control"] == "no-store"
    response = app.test_client().get("/readyz")
    assert response.status_code == 503 and response.json == {"status": "not ready"}


@pytest.mark.parametrize("hosts", [[], ["*"], [".example.com"], ["http://example.com"]])
def test_production_rejects_broad_or_invalid_trusted_hosts(tmp_path, hosts):
    with pytest.raises(RuntimeError, match="trusted hosts"):
        make_app(tmp_path, TRUSTED_HOSTS=hosts)


def test_production_rejects_untrusted_host(tmp_path):
    app = make_app(tmp_path, TRUSTED_HOSTS=["localhost", "shortex.example"])
    client = app.test_client()
    assert client.get("/healthz", headers={"Host": "shortex.example"}).status_code == 200
    assert client.get("/healthz", headers={"Host": "evil.example"}).status_code == 400


@pytest.mark.parametrize("proxy,expected_ip,expected_scheme", [("0", "127.0.0.1", "http"), ("1", "192.0.2.8", "https")])
def test_proxy_trust_is_explicit(tmp_path, proxy, expected_ip, expected_scheme):
    app = make_app(tmp_path, SHORTEX_TRUST_PROXY=proxy)

    @app.get("/test-proxy")
    def proxy_check():
        return {"ip": request.remote_addr, "scheme": request.scheme, "host": request.host}

    response = app.test_client().get("/test-proxy", headers={
        "X-Forwarded-For": "192.0.2.5, 192.0.2.8",
        "X-Forwarded-Proto": "https", "X-Forwarded-Host": "evil.example",
    })
    assert response.json == {"ip": expected_ip, "scheme": expected_scheme, "host": "localhost"}


def test_redis_outage_fails_closed(tmp_path):
    app = make_app(tmp_path)
    client = app.test_client()
    response = client.get("/login", base_url="https://localhost")
    csrf = re.search(rb'name="csrf_token" value="([^"]+)"', response.data).group(1).decode()
    response = client.post("/login", base_url="https://localhost",
                           headers={"Referer": "https://localhost/login"},
                           data={"email": "test@example.com", "password": "synthetic", "csrf_token": csrf})
    assert response.status_code == 503
    assert b"127.0.0.1" not in response.data


@pytest.fixture
def redis_url():
    url = os.getenv("SHORTEX_TEST_REDIS_URL")
    if not url:
        pytest.skip("Set SHORTEX_TEST_REDIS_URL to run real Redis integration tests")
    assert Redis.from_url(url, socket_connect_timeout=2).ping()
    return url


def test_real_redis_rate_limit_and_readiness(tmp_path, redis_url):
    app = make_app(tmp_path, RATELIMIT_STORAGE_URI=redis_url)
    client = app.test_client()
    assert client.get("/readyz").status_code == 503  # no model
    snapshot = Path(app.config["MODEL_CACHE_DIR"]) / ("models--" + MODEL_ID.replace("/", "--")) / "snapshots" / MODEL_REVISION
    snapshot.mkdir(parents=True)
    # Test presence check only; these dummy bytes are NOT valid model weights.
    for filename in MODEL_FILES:
        (snapshot / filename).write_bytes(b"synthetic")
    assert client.get("/readyz").json == {"status": "ready"}
    response = client.get("/login", base_url="https://localhost")
    csrf = re.search(rb'name="csrf_token" value="([^"]+)"', response.data).group(1).decode()
    for _ in range(5):
        response = client.post("/login", base_url="https://localhost",
                               headers={"Referer": "https://localhost/login"},
                               data={"email": "test@example.com", "password": "synthetic", "csrf_token": csrf})
        assert response.status_code == 401
    response = client.post("/login", base_url="https://localhost",
                           headers={"Referer": "https://localhost/login"},
                           data={"email": "test@example.com", "password": "synthetic", "csrf_token": csrf})
    assert response.status_code == 429
    assert limiter.storage.check()
    keys = list(Redis.from_url(redis_url).scan_iter(match="LIMITS:*"))
    assert keys  # real Redis-backed rate-limit counters
