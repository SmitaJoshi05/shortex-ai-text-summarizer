"""Single synchronous worker: one model copy and a hard worker timeout."""
import os

# Container port is isolated from public networks by Compose.
bind = "0.0.0.0:8000"
workers = 1
worker_class = "sync"
threads = 1
timeout = int(os.getenv("SHORTEX_MODEL_TIMEOUT_SECONDS", "300")) + 60
graceful_timeout = 30
preload_app = False
# ProxyFix, not Gunicorn, interprets trusted forwarding headers.
forwarded_allow_ips = ""
# No request URL or access log; application emits sanitized errors.
accesslog = None
errorlog = "-"
# Gunicorn creates its private heartbeat file using tempfile.mkstemp.
worker_tmp_dir = None
control_socket_disable = True
