# Shortex — Privacy-conscious AI Text Summarizer

A full-stack document summarization application that uses Google's pretrained **PEGASUS-XSum** model to generate concise summaries of text, PDF and TXT documents locally. Shortex combines bounded CPU inference, secure authentication, and optional summary history in a responsive web interface.

**Python · Flask · PyTorch · Transformers · SQLite · Redis · Docker**

[![CI and security](https://github.com/SmitaJoshi05/shortex-ai-text-summarizer/actions/workflows/ci.yml/badge.svg?branch=enhancement%2Fportfolio-remediation)](https://github.com/SmitaJoshi05/shortex-ai-text-summarizer/actions/workflows/ci.yml)

![Shortex landing page](docs/screenshots/landing.png)

## Why Shortex?

Reading lengthy reports, notes and articles takes time. Sending documents to an external summarization service may also introduce unwanted data exposure. Shortex provides a local inference workflow with explicit controls over what is stored, while addressing common full-stack application security risks such as unauthorized access, unsafe uploads and excessive inference requests.

It is a portfolio project demonstrating **applied NLP, backend engineering, secure software development and DevSecOps**. It uses a pretrained model, not a custom-trained model or a commercial hosted AI API.

## Features

| Summarization | Security and privacy |
| --- | --- |
| Paste text or upload UTF-8 TXT/PDF (5 MiB, up to 30 PDF pages) | Guest summarization without account or database history |
| Short, medium and long output-token caps | Argon2id password hashing and revocable server-side sessions |
| Hierarchical processing for documents longer than one model context | CSRF protection, strict cookies, CSP, trusted-host checks |
| Word and character counts, processing time and text fingerprints | Owner-scoped history, explicit save consent and retention |
| Copy or export summaries as TXT; responsive keyboard-friendly interface | Bounded document parsing and inference, Redis-backed rate limiting |
| Search, sort, paginate, download or delete saved summaries | Pinned model revision and file-level SHA-256 integrity checks |

## Application preview

![Shortex summarization workspace](docs/screenshots/workspace.png)

![Shortex saved summary history](docs/screenshots/history.png)

The preview uses synthetic text and a disposable account. Screenshots show the actual web application with fixture-generated summary output and metrics, not a model benchmark or a design mockup. [Mobile preview](docs/screenshots/mobile.png). For model validation and screenshot provenance, see [final validation](docs/phase-8-release.md).

## Architecture

```mermaid
flowchart LR
    U["Browser"] -->|"HTTPS"| P["Caddy reverse proxy"]
    P -->|"Private frontend network"| F["Gunicorn / Flask"]
    subgraph Application
        F --> A["Authentication and CSRF"]
        F --> D["Bounded TXT/PDF extraction"]
        D --> I["Hierarchical summarization service"]
        I --> M["PEGASUS-XSum CPU inference"]
        F --> H["Owner-scoped history"]
    end
    M --> C[("Pinned local model cache")]
    A --> S[("SQLite: users, sessions and summaries")]
    H --> S
    F -->|"Private backend network"| R["Redis rate limiting"]
```

**Data flow:** Input → validation and extraction → tokenization → bounded model windows → hierarchical summary reduction → presentation and optional persistence. The model weights and tokenizer are prepared explicitly and loaded locally; document content is not sent to a hosted inference API. The web application does not load model weights at startup.

### Data model

```mermaid
erDiagram
    USER ||--o{ AUTH_SESSION : owns
    USER ||--o{ SUMMARY : saves
    USER {
        integer id PK
        string email UK
        string password "Argon2id hash for new accounts"
    }
    AUTH_SESSION {
        string token_digest PK
        integer user_id FK
        integer expires_at
    }
    SUMMARY {
        integer id PK
        integer user_id FK
        text summary
        integer created_at
        integer expires_at
        text text "Legacy original text only"
    }
```

SQLite is the supported database. Each account owns its sessions and summaries; migrations preserve valid legacy records. New summaries never persist original input. Legacy original text may remain until deleted. Expired summaries disappear from history immediately; physical cleanup requires the scheduled retention command.

## Technology stack

| Layer | Technologies |
| --- | --- |
| Frontend | HTML, CSS, vanilla JavaScript, Jinja |
| Backend | Python 3.12, Flask, SQLAlchemy, Flask-WTF, Flask-Limiter |
| AI | PyTorch CPU, Hugging Face Transformers, PEGASUS-XSum, SentencePiece |
| Document processing | pypdf, UTF-8 text extraction |
| Storage | SQLite, Redis, SQLAlchemy migrations |
| Application security | Argon2id, SHA-256, HMAC, CSRF, revocable sessions |
| Deployment | Gunicorn, Caddy, Docker Compose |
| DevSecOps | GitHub Actions, pytest, Coverage.py, Bandit, pip-audit, Trivy, Dependabot |

## Run locally

### Prerequisites

- Python 3.12 and a virtual environment.
- Internet access for dependency installation and the one-time model download.
- Sufficient RAM and disk for CPU inference (the checkpoint is approximately 2.28 GB; allow additional memory/disk for the runtime).

```bash
git clone https://github.com/SmitaJoshi05/shortex-ai-text-summarizer.git
cd shortex-ai-text-summarizer
# While the remediation pull request is open:
git switch enhancement/portfolio-remediation
python -m venv .venv
```

Activate the environment: Linux/macOS `source .venv/bin/activate`; Windows PowerShell `.venv\Scripts\Activate.ps1`. On Linux/Windows, install the CPU wheel first; on macOS, use the platform-supported PyTorch package.

```bash
python -m pip install torch==2.16.0 --index-url https://download.pytorch.org/whl/cpu
python -m pip install -r requirements.txt
```

Copy `.env.example` to `.env` and set `SHORTEX_SECRET_KEY` to a unique random value generated by:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Never commit your .env, database, signing secret or model cache. Local defaults use SQLite and in-memory rate limiting.

```bash
flask --app app:create_app prepare-model
flask --app app:create_app run
```

Visit [http://127.0.0.1:5000](http://127.0.0.1:5000). Preparation verifies all pinned model files before use. The first inference request loads the model; later requests reuse it. The Flask development server is for local development only.

### Docker HTTPS deployment

Use the [deployment guide](docs/phase-7-deployment.md) to create a protected signing secret, build all three images, prepare the checkpoint, and start the Compose stack. The guide covers local TLS trust, health checks, backups and public deployment requirements. Default port binding is loopback only.

## Security engineering

| Risk | Implemented mitigation |
| --- | --- |
| Credential theft | Salted Argon2id hashes; upgrade supported legacy hashes on login; fail closed on plaintext |
| Session replay or stale authorization | Signed cookie + digest of a random revocable identifier in the database; 30-minute expiry; revalidate session atomically when saving |
| CSRF and cross-account access | CSRF tokens on unsafe methods; HTTPS same-origin checks; owner-scoped reads and deletes |
| Unsafe input | Request, upload, text, page, decompression and parser-work limits; encrypted PDFs rejected; escaped output |
| Resource exhaustion | Per-IP and account rate limits, one inference slot per process, token/call/time budgets; Redis fail-closed production storage |
| Supply chain and model tampering | Pinned runtime dependencies and model revision, verified SHA-256 artifact hashes, SafeTensors-only local loading |
| Unintended retention | Opt-in summaries only, 30/90-day or indefinite retention, purge command, generic error responses |
| Deployment exposure | Private networks, non-root application, protected signing secret, read-only runtime and TLS |

SHA-256 text fingerprints identify exact extracted input and output bytes, not truth, authorship, digital signatures or encryption. Database content is not application-level encrypted; protect deployment volumes and backups.

See [security policy](SECURITY.md), [security validation](docs/phase-6-security-validation.md), and [release checklist](docs/phase-8-release.md) for residual risks. Do not use real confidential information for demonstrations.

## Tests and performance

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

The full integration suite includes a tiny real PEGASUS CPU adapter test (requires AI dependencies) and a real Redis test (set `SHORTEX_TEST_REDIS_URL` to a dedicated disposable Redis database). No full checkpoint download is required for these automated tests.

```bash
flask --app app:create_app benchmark-model
```

The separate benchmark exercises the actual pretrained checkpoint on synthetic short and multi-chunk text. It reports source tokens, generation calls, elapsed time and character counts. These are observations, not accuracy, ROUGE, latency guarantees or production throughput measurements. See [final validation](docs/phase-8-release.md).

## Repository guide

```text
app.py, config.py, errors.py     Application factory and configuration
auth.py, security.py             Authentication and access controls
routes.py                        Summarization and history routes
db.py, migrations.py             SQLite models and versioned upgrades
model.py, services/              Local model adapter and application services
templates/, static/              Responsive UI
tests/, scripts/                 Regression and deployment smoke tests
Dockerfile, compose.yaml         Containerized deployment
deploy/                          Reverse proxy and infrastructure images
.github/                         CI and dependency update automation
docs/                            Technical documentation and screenshots
```

### Documentation

- [Web routes and form contract](docs/routes.md)
- [Backend, migrations and privacy](docs/phase-3-backend.md)
- [Model architecture, limits and historical benchmarks](docs/phase-4-inference.md)
- [Testing and security controls](docs/phase-6-security-validation.md)
- [Deployment and DevSecOps](docs/phase-7-deployment.md)
- [Release validation and outstanding risks](docs/phase-8-release.md)
- [Changelog](CHANGELOG.md)

## Limitations and future work

PEGASUS-XSum is an English news-oriented abstractive model; summaries may omit or misstate details. The model is not trained or evaluated by this project, scanned/image-only PDFs are not OCR-processed, and long input is limited by the configurable token and inference budget. Production deployment is single-host/single-worker; distributed inference and independent application penetration testing remain future work. The historical repository exposure requires owner review before a public production release.

## Project and attribution

Maintained by [Smita Joshi](https://github.com/SmitaJoshi05). Shortex uses the third-party pretrained [Google PEGASUS-XSum model](https://huggingface.co/google/pegasus-xsum), using the pinned SafeTensors conversion from [conversion-bot PR 18](https://huggingface.co/google/pegasus-xsum/discussions/18), verified by digest. The conversion is unmerged upstream; only its fixed artifact and matching configuration/tokenizer files are accepted. Third-party dependencies and the model retain their respective terms. No project-wide license has been selected; do not assume a license from repository visibility.
