# Changelog

## Unreleased — portfolio remediation

- Replaced insecure account handling with Argon2id, revocable sessions, CSRF
  protection, owner-scoped queries, security headers and generic errors.
- Modular Flask application factory, SQLite migrations, opt-in history and
  retention controls; removed tracked local environments/runtime data from
  the current tree without rewriting repository history.
- Pinned local PEGASUS inference and verified model artifact hashes.
  Bounded hierarchical summarization, configurable output length, and explicit
  model preparation/benchmark CLI.
- Responsive interface with input validation, metrics, copy/export and
  searchable summary history.
- Expanded regression and security tests, post-inference authorization,
  PDF resource bounds, dependency remediation and static analysis.
- Added non-root container runtime, independently updated infrastructure
  images, TLS reverse proxy, Redis, health checks and automated CI/image scans.
- Added recruiter-focused README, architecture diagrams, route documentation,
  screenshots and security/release documentation.

No release tag or merge is implied by this changelog. See the release checklist
for validation status and outstanding risks.
