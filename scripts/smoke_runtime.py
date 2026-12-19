"""Exercise two actual Gunicorn processes sharing Redis (synthetic data only)."""
import http.client
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import urlencode


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def request(port, path, method="GET", payload=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request(method, path, body=payload, headers={
            "Host": "localhost", "X-Forwarded-Proto": "https", **(headers or {})
        })
        response = conn.getresponse()
        return response.status, dict(response.getheaders()), response.read()
    finally:
        conn.close()


def wait_for_worker(process, port):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("Gunicorn worker exited during startup")
        try:
            if request(port, "/healthz")[0] == 200:
                return
        except OSError:
            pass
        time.sleep(0.25)
    raise RuntimeError("Gunicorn startup timed out")


def main():
    redis_url = os.environ["SHORTEX_TEST_REDIS_URL"]
    with tempfile.TemporaryDirectory(prefix="shortex-smoke-") as directory:
        env = {**os.environ, "SHORTEX_ENV": "production",
               "SHORTEX_SECRET_KEY": secrets.token_urlsafe(48),
               "SHORTEX_SECRET_KEY_FILE": "",
               "SHORTEX_DATABASE_URI": "sqlite:///" + str(Path(directory) / "test.db"),
               "SHORTEX_MODEL_CACHE_DIR": str(Path(directory) / "cache"),
               "SHORTEX_RATELIMIT_STORAGE_URI": redis_url,
               "SHORTEX_RATELIMIT_KEY_PREFIX": "smoke-" + secrets.token_hex(12),
               "SHORTEX_TRUSTED_HOSTS": "localhost",
               "SHORTEX_TRUST_PROXY": "1"}
        processes = []
        ports = []
        try:
            for _ in range(2):
                port = free_port()
                process = subprocess.Popen(
                    [sys.executable, "-m", "gunicorn", "--config", "gunicorn.conf.py",
                     "--bind", f"127.0.0.1:{port}", "app:create_app()"], env=env,
                )
                processes.append(process)
                ports.append(port)
                wait_for_worker(process, port)
                assert request(port, "/readyz")[0] == 503  # no checkpoint downloaded
                assert request(port, "/healthz", headers={"Host": "invalid.example"})[0] == 400
            status, headers, html = request(ports[0], "/login")
            assert status == 200
            cookie = SimpleCookie(headers["Set-Cookie"])
            csrf = re.search(rb'name="csrf_token" value="([^"]+)"', html).group(1).decode()
            assert cookie["session"]["secure"]
            payload = urlencode({"email": "synthetic@example.com", "password": "synthetic",
                                 "csrf_token": csrf})
            post_headers = {"Content-Type": "application/x-www-form-urlencoded",
                            "Cookie": "session=" + cookie["session"].value,
                            "Referer": "https://localhost/login",
                            "X-Forwarded-For": "192.0.2.42"}
            for index in range(5):
                assert request(ports[index % 2], "/login", "POST", payload, post_headers)[0] == 401
            assert request(ports[1], "/login", "POST", payload, post_headers)[0] == 429
            print("PASS: two Gunicorn processes share Redis rate counters; TLS cookie, host, and health checks passed.")
        finally:
            for process in processes:
                process.terminate()
            for process in processes:
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


if __name__ == "__main__":
    main()
