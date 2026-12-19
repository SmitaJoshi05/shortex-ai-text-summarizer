# Phase 2 security remediation and migration

This branch is work in progress. It is not production-ready. The default branch is unchanged pending final approval.

## Local development and testing

Use Python 3.12 and a fresh virtual environment; do not use the previously committed environment. Install the web/test dependencies for security tests (no model download):

```sh
python -m venv .venv
# Activate .venv using the instructions for your operating system.
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

For local web startup, copy .env.example to .env, generate a unique secret using
`python -c "import secrets; print(secrets.token_urlsafe(48))"` and set SHORTEX_SECRET_KEY in .env.
Run `python app.py` (local development only). The application can start without Transformers;
actual summarization requires the AI dependencies in requirements.txt and model weights. The
original Pegasus implementation and unpinned AI dependencies are not yet verified (Phase 4).
Web tests stub inference and do not claim model quality or model compatibility.

## Data and legacy accounts

- Current tracking no longer contains the runtime database, uploaded document, virtual environment
  or compiled bytecode. Files in previous commits remain obtainable from Git history.
  Do not reuse the previously exposed Flask secret. Generate a new secret for each deployment
  and invalidate old cookies. Assess any exposed database/document and reset affected passwords
  (and any reused elsewhere). History rewriting, deletion or remote settings changes require separate approval.
- Prefer a fresh instance/users.db. Before reusing an existing private database, back it up outside
  the repository, secure its filesystem permissions and review account records privately.
  Existing User and Summary tables are retained; startup creates the new AuthSession table
  if missing. Formal migrations and database retention are scheduled for Phase 3.
- New passwords use Argon2id. Valid legacy Werkzeug scrypt/PBKDF2 hashes are upgraded on login.
  Plaintext or unknown-format credentials are never accepted. A trusted operator with local access
  can interactively reset a known account using `flask --app app reset-password`; type the email
  and new password at the prompt rather than passing credentials on the command line.
  Password reset revokes all of that user's sessions. Case-insensitively ambiguous accounts
  require manual, reviewed resolution; the application fails closed rather than choosing one.
- Logged-in summarization still automatically saves original text and its summary, with clear
  notice in the workspace. Explicit saving and retention controls are Phase 3. Guests do not
  save database records. Uploads are processed in memory and are not written to uploads/.

## Controls and limits

- CSRF is enforced by Flask-WTF on mutating methods; logout and deletion are POST-only.
  HTTPS requests must also be same-origin; the Referrer-Policy allows same-origin referrers.
- Authenticated sessions use a server-side digest of a random token and a 30-minute absolute
  lifetime. Logout and password reset revoke tokens. Expired rows are removed during successful
  authentication. Cookies use HttpOnly and SameSite=Lax; Secure in production.
- Sign-up, login, and inference POSTs have per-IP rate limits; login also has a per-account limit.
  Inference has a one-at-a-time bound per process. Shared storage is mandatory in production
  (Redis supported). Configure trusted reverse-proxy handling deliberately before deployment;
  the app does not trust arbitrary forwarding headers. Redis availability, distributed inference
  budgets and production server/container operation are not yet verified.
- Request limit: 6 MiB, uploads 5 MiB, extracted text 50,000 characters, PDF 30 pages.
  TXT must be UTF-8 without unsupported control bytes. PDFs must have a PDF signature and parse
  successfully; encrypted files and malformed uploads are rejected. These bounds do not guarantee
  a parser CPU/memory sandbox; robust parsing budgets are planned for Phase 4.
- CSP allows local assets only, blocks framing and plugin objects, and disallows inline scripts/styles.
  No external CDN JavaScript is used. Dynamic responses are marked no-store.
- Set SHORTEX_ENV=production, a unique secret and SHORTEX_RATELIMIT_STORAGE_URI (a private shared
  Redis URI); terminate TLS appropriately and use an actual production WSGI server rather than
  Flask's development server or debug CLI. Never expose Redis publicly. Deployment and Redis
  connectivity validation are scheduled for Phase 7.

## Exposure assessment

The original two commits both contained the same hardcoded Flask signing secret and tracked
SQLite runtime database and an uploaded document. The historical virtual environment and
compiled bytecode also remain in Git objects. The first-party text source and historical
changed text files were reviewed in Phase 1; no claim of exhaustive scanning of all binary or
third-party objects is made. No historical data or credentials were reproduced in this document.
Do not consider zero provider secret-scanning alerts proof of safety.


> Phase 3 supersedes automatic signed-in history storage and startup schema creation. See [Phase 3 backend and privacy notes](phase-3-backend.md).

> Phase 6 adds parser resource controls, post-inference session authorization
> and dependency/security scanning; see [Phase 6](phase-6-security-validation.md).
