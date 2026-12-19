# Phase 7 — deployment and DevSecOps

## Deployment topology

```mermaid
flowchart LR
  Browser["Browser / HTTPS"] --> Proxy["Caddy TLS reverse proxy"]
  Proxy -->|"Private frontend network"| Web["Gunicorn: one sync worker / Flask"]
  Web -->|"Private backend network"| Redis["Redis shared rate limits"]
  Web --> DB[("Persistent SQLite database")]
  Web --> Model[("Read-only pinned model cache")]
  Prepare["Explicit model-init command"] -->|"Download + SHA-256 check"| Model
```

The application image runs as UID/GID 10001, with a read-only root filesystem,
private writable temporary storage, no added Linux capabilities and
no-new-privileges. Only Caddy publishes ports. Neither Redis nor Gunicorn
publishes a host port. Default HTTPS/HTTP bindings are loopback; opting into
public deployment requires explicit host/bind configuration. Redis and
database data are persistent named volumes. The application has no external
network on the normal Compose topology; model initialization uses a separate
network for downloading and verifies the pinned files. Runtime uses local
inference with the model cache mounted read-only.

Gunicorn uses one synchronous worker, because each worker otherwise owns a
separate model and inference guard. The worker timeout is the configured model
budget plus 60 seconds (360 seconds with the default); this is a worker
termination boundary, not a guaranteed graceful cancellation. A single worker
may not answer health probes while generating; Docker liveness uses a longer
retry window. The default container limit is 6 GiB RAM and 2 CPU cores for the
web service; allow at least 8 GiB host RAM and generous additional disk space
for the image and 2.28 GB checkpoint. These are starting limits, not tested
capacity promises. Configure an external queue/service before scaling workers.

Redis uses a private network with no public port, a bounded memory policy and
append-only persistence; Redis outages fail closed. A dedicated authenticated,
TLS-enabled Redis instance is preferable when deploying across hosts.
Caddy rebuilds the stock modules with pinned patched Go dependencies and copies the binary into an Alpine-patched upstream runtime image; unlike the app and Redis, the proxy may run
as root with only the NET_BIND_SERVICE capability. Do not attach untrusted
containers to the internal networks. Image tags use maintained version
families (not immutable digests). Redis and Caddy derivative images apply current Alpine package upgrades at build time; rebuild and review scans regularly.

## Local HTTPS deployment on a Docker-capable Linux host

Prerequisites: Docker Engine with Compose v2, a CPU-compatible linux/amd64
host, and enough RAM/disk. Run these from the repository root. For a new
installation only, generate a signing secret in a protected local directory:

```sh
cp .env.example .env
mkdir -m 700 .secrets
python3 -c 'import secrets; print(secrets.token_urlsafe(48))' > .secrets/shortex_secret
chmod 444 .secrets/shortex_secret
```

The directory is private to the host operator; the file is readable by the
non-root container through the Compose secret mount. Do not commit the file,
paste it into logs, or overwrite an existing installation's signing secret
unless intentionally rotating it. Docker/host administrators can still access
the secret. The application accepts either the existing environment variable
or the new file option, not both. Compose uses the file option exclusively.

```sh
docker compose --profile prepare config --quiet
docker compose build --pull web redis proxy
docker compose --profile prepare run --rm --no-deps model-init
docker compose up -d --wait
docker compose ps
```

Model initialization is an explicit one-off action and may take time.
Do not start serving users until preparation succeeds. The local hostname
uses Caddy's local certificate authority. Copy only its public root
certificate and install it as trusted on your own development client if
needed; do not disable TLS verification:

```sh
docker compose cp proxy:/data/caddy/pki/authorities/local/root.crt ./shortex-local-root.crt
curl --cacert ./shortex-local-root.crt https://localhost/healthz
curl --cacert ./shortex-local-root.crt https://localhost/readyz
```

Open https://localhost once the local CA is trusted. Check that guest
summarization works, then test signup, login, opt-in history and deletion with
synthetic text. Run the real benchmark explicitly:

```sh
docker compose exec -T web flask --app app:create_app benchmark-model
```

Do this during a maintenance window, not while serving users, because it
starts a separate model process and can exceed the memory budget. If using
a 6 GiB web limit, instead stop web and use a one-off web container with
`docker compose run --rm --no-deps web flask --app app:create_app benchmark-model`,
then restart web.

## Public deployment

Before exposure, finish the Phase 8 review and verify a successful container
build, image scan and full checkpoint benchmark. For deployment on a server
you control, set `SHORTEX_HOST` in .env to a DNS hostname pointing to that
server, set both bind values to `0.0.0.0`, allow TCP 80/443 through the host
firewall and use Caddy's automated public TLS. Do not open the Redis or web
ports. Caddy is the single forwarding-header trust boundary; keep
`SHORTEX_TRUST_PROXY=0` for deployments without that exact trusted topology.
Flask rejects hosts outside the explicit allowlist; only the proxy may
supply the trusted forwarded client IP and protocol. Do not enable this
setting behind arbitrary direct clients or an unreviewed proxy chain.

## Health, maintenance and privacy

- `/healthz`: process is responding; no DB or model load required.
- `/readyz`: database query, limiter storage ping and pinned snapshot file
  presence checks. Returns 503 when incomplete. This is not a full model
  inference or digest test. SHA-256 verification still occurs before loading
  the model. No dependency paths or credentials are returned.
- Use `docker compose logs web` for sanitized application errors. Access
  logging is off by default; third-party or infrastructure logs may still
  require redaction. Never enable request-body logging.
- Schedule `docker compose exec -T web flask --app app:create_app purge-expired-summaries`
  according to your retention policy. Back up and restore SQLite using a
  consistent offline backup or SQLite's backup API. Stop the web service
  before copying the database volume; protect backups as private data.
- `docker compose down` stops containers without deleting data. Never use
  `down --volumes` on a deployed environment unless intentionally deleting
  its database, Redis and certificate/model caches.
- Rotate a signing secret by replacing the protected file and recreating the
  web service; old client cookies become invalid. Historical repository data
  exposure still requires a separate review and remediation.

## CI and security automation

`.github/workflows/ci.yml` runs on main/enhancement pushes and main pull
requests with read-only repository permissions, pinned first-party action
commits, and no persisted checkout token. It runs:

1. CPU runtime installation, dependency consistency check and complete tests
   with a live Redis service (85% combined statement/branch coverage gate).
2. Two independent Gunicorn processes sharing Redis counters.
3. Bandit and pip-audit, including a separate PyTorch public base version check.
4. Compose validation, fresh Docker image build, disposable Redis/web/Caddy
   stack, non-root/health/TLS checks, and a Trivy image scan of the app, Redis
   and Caddy images. The scanner archive is pinned by SHA-256; fixed high or
   critical vulnerabilities fail CI, while unfixable high/critical findings
   are still reported for review.
5. Cleanup of the disposable stack, never a live deployment.

Dependabot configuration requests weekly checks for Python, Docker and
GitHub Actions dependencies once this configuration is on the default
branch. Review updates and CI results rather than enabling automatic merges.
The workflow builds and tests images; no registry publishing, cloud
deployment, credential access, or merge is configured.

## Local validation and remaining deployment gates

- 130 tests passed (12 added since Phase 6), including a real Redis 8.4.0
  integration test and the tiny actual CPU PEGASUS test. Combined statement
  and branch coverage: 91%.
- Two independent Gunicorn 27.0.1 processes shared Redis counters: the sixth
  combined failed login was rejected with 429, and health, unauthorized host
  rejection and secure cookie checks passed. Failure of the Redis backend
  returns a generic 503 without accepting the rate-limited request.
- Docker Compose 2.40.3 validated the profile-aware configuration; Caddy
  2.10.2 validated the TLS reverse-proxy configuration.
- Pip-audit reported no known vulnerabilities in the audited runtime set
  (66 auditable packages; CPU-suffixed PyTorch checked by its base version
  in Phase 6). Bandit reported no unsuppressed findings.
- Docker Engine is not available in the local execution environment;
  container build/run, image scanning, named-volume ownership and end-to-end
  container TLS smoke remain dependent on the GitHub Actions run or a
  Docker-capable machine. No deployment or public exposure was performed.
- The full pretrained model re-benchmark is still pending; Phase 6's
  download timed out and only the tiny real inference adapter was retested.
  This is not proof of production readiness or a full penetration test.
- Actionlint 1.7.11 accepted the CI workflow. A separate local, non-container
  Caddy/Gunicorn/Redis HTTPS smoke test also passed using a temporary local CA
  and verified TLS (without bypassing certificate validation), secure session
  cookie and readiness checks. It does not substitute for the Docker test.

> Phase 8 follow-up: the initial CI build, actual container HTTPS smoke and Python checks passed, but Trivy detected fixable BusyBox issues in the unpatched Redis image. The Dockerfiles in deploy/redis and deploy/caddy now update Alpine packages at build time; CI scans the exact three images used by Compose. The fixable high/critical gate remains unchanged.

> Phase 8 outcome: [CI run 50491925943](https://github.com/SmitaJoshi05/shortex-ai-text-summarizer/actions/runs/50491925943) passed all jobs, including the actual fresh Compose build, non-root and TLS smoke tests, and all three image scans with the unchanged fixable HIGH/CRITICAL gate. The application now uses Debian 13 slim with package updates. The full pinned SafeTensors CPU benchmark passed separately; see [Phase 8 validation](phase-8-release.md). Unfixable findings are still reported, not silently interpreted as passing a zero-vulnerability standard.
