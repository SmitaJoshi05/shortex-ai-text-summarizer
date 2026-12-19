# Phase 3 — backend architecture and database improvements

## Architecture

- `app.py`: application factory and extension initialization; retains the lazy inference adapter and single-process guard.
- `config.py`: environment configuration and production security checks.
- `auth.py`: authentication blueprint and local password-recovery command.
- `routes.py`: summarization/history blueprint; existing public URL paths remain unchanged.
- `services/accounts.py`, `services/documents.py`, `services/history.py`: account validation, bounded extraction, persistence and retention.
- `security.py`, `errors.py`: reusable authorization, CSRF, limiting, server-side sessions, secure headers, sanitized errors and rollback.
- `db.py`, `migrations.py`: schema and transactional, versioned SQLite upgrade.

## Upgrading a Phase 2 database

1. Stop the old application and back up the SQLite database (including any WAL state; a SQLite backup made while the database is consistent is preferred). Keep the backup private.
2. Install `requirements-web.txt` (or `requirements-dev.txt` for tests); configure the existing secret/database URI via environment variables.
3. Start the factory with `flask --app app:create_app run` for local development. Startup runs the schema upgrade under a SQLite write lock and records version 1. New databases are initialized at the same version.
4. Inspect legacy records and test sign-in/history with a synthetic account. Do not run an older version of the application against an upgraded schema; restore the backup to roll back.
5. If migration refuses to run, inspect a private copy of the database for unexpected schema, invalid foreign keys or null summary data. No migration is committed on failure. Do not delete production records merely to make an upgrade pass.

Migrations target SQLite (the existing configured default). PostgreSQL and other engines require separate tested migrations and are rejected before connecting. Existing valid user, summary and authentication-session rows are copied unchanged. Legacy summary creation and expiry timestamps remain null because historical dates are unknown. Existing originals are kept until their owner deletes them. New rows use UTC epoch seconds, owner foreign keys, expiry constraints and history indexes. Foreign keys are enforced per connection; account deletion cascades to summaries and sessions.

## Privacy and history

- Guest and signed-in summarization are transient by default. Explicit sign-in and an unchecked-by-default save option are required to persist a generated summary.
- No new original text, uploaded file or filename is stored in history. Generated summaries may themselves contain sensitive information.
- Saved summaries default to 30-day retention; the user can select 90 days or keep until deleted. Expired rows are excluded from history immediately.
- The history view is owner-scoped, paginated (20 records by default), sortable, and supports individual and confirmed bulk deletion. CSRF applies to writes.
- To physically remove expired records from the live database, schedule this command daily using the same application environment:

  ```sh
  flask --app app:create_app purge-expired-summaries
  ```

  The command is idempotent and leaves historical/indefinite records untouched. Scheduling is an operator responsibility, not a background job guaranteed by the app.
- SQLite secure_delete is enabled, but deletion is not a guarantee of forensic erasure from backups, WAL files, temporary parser storage or filesystem snapshots. Protect the database and backups using deployment filesystem permissions, encrypted volumes and a backup retention policy. Application-level content encryption is not implemented; hashing is not encryption.
- Application failure logs are generic; avoid enabling request-body logging in upstream proxies or servers.

## Verification

Run `python -m pytest -q` with the dev dependencies. Phase 2 security regressions remain in place; tests requiring saved history now explicitly opt in. Phase 3 tests exercise default non-persistence, upload privacy, retention, pagination, owner-scoped bulk deletion, rollback, database constraints, migration preservation and migration rollback.

The real Pegasus inference pipeline and production Redis integration are not covered by these tests. Phase 4 remains responsible for model architecture and inference quality/performance.

> Phase 4 supersedes the inference adapter and benchmark limitation in this report. See [Phase 4 model and inference improvements](phase-4-inference.md).
