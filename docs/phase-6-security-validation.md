# Phase 6 — testing and security validation

## Scope

This phase builds on the Phase 2–5 remediation branch, not the original default
branch. Testing used synthetic data in isolated local SQLite databases. No live
service was attacked, and no real user data was used. This is a targeted source
and dependency review, not an independent penetration test or production
certification.

## Remediation

| Finding | Change |
| --- | --- |
| Session can expire or be revoked while inference is running | A single conditional SQL INSERT checks the matching server-side token, account and expiry when saving. If authorization is gone, return 403 and persist nothing. |
| Previously unbounded PDF parser internals | Per-extraction pypdf configuration bounds decompression, decoding/parsing work, page-tree depth and entries, and form invocation count. External JBIG2 decoding is disabled. Existing size/page/text limits remain. |
| PDF parser warnings may expose document fragments | Application initialization prevents the pypdf logger namespace from propagating raw diagnostics to root application log handlers. Responses retain generic validation errors. |
| Rate-limit privacy and fail-open configuration | Account limiter keys now use secret-keyed HMAC-SHA256 rather than publicly guessable plain hashes. Production requires Redis or TLS Redis, disables error swallowing and in-memory fallback, and enforces CSRF methods and host-only cookies. |
| Session cookie field validation | Require the expected URL-safe random token format and a positive integer user ID; revocation checks token ownership. |
| Known dependency advisories | Upgrade CPU PyTorch 2.9.1 to 2.16.0, Transformers 4.57.6 to 5.27.1, and explicitly pin setuptools 84.1.0. Adapt PEGASUS EOS handling for Transformers 5. |
| Only checkpoint weights were verified | SHA-256 validation now covers all seven allowed pinned snapshot artifacts, including configuration and tokenizer data. The six small metadata files were retrieved at the pinned revision and their Git blob IDs checked against the inspected revision. |
| Static SQL and model-loading findings | Replace the migration's dynamic copy statement with fixed SQL literals. Two narrowly scoped Bandit B615 suppressions cover only the local, pinned, checksum-verified model/tokenizer loaders; no remote model code or runtime download is enabled. |

The model cache must remain controlled by the operator; checksum verification
is not a defense against a malicious local operator or concurrent cache
replacement. These limits reduce denial-of-service risk but are not hard
CPU/memory isolation. A process-level inference gate is not a distributed
queue. Reverse-proxy trust, hard worker limits, Redis connectivity and
container isolation remain Phase 7 work.

## Reproduce local verification

Use a clean Python 3.12 virtual environment. Install the CPU wheel (on
Linux/Windows) first, then the project and security tools.

```sh
python -m pip install torch==2.16.0 --index-url https://download.pytorch.org/whl/cpu
python -m pip install -r requirements.txt -r requirements-security.txt
python -m coverage run --branch --include="$PWD/*" --omit="$PWD/tests/*" -m pytest -q
python -m coverage report
python -m bandit -r app.py auth.py config.py db.py errors.py migrations.py model.py routes.py security.py services
python -m pip_audit
```

CPU-wheel local version suffixes (e.g. `+cpu`) may not resolve on PyPI.
Audit the corresponding public base version separately; use the installed
package scan for the rest of the environment.

```sh
printf 'torch==2.16.0\n' > /tmp/shortex-torch-audit.txt
python -m pip_audit -r /tmp/shortex-torch-audit.txt --no-deps --disable-pip
```

The last command is an advisory check for the base package version, not a
wheel integrity check. Audit results change with the advisory database.
Direct requirements are pinned, but this is not a complete hashed lock.

## Security test matrix

- Authentication: Argon2id, legacy hash migration, generic failures, token
  rotation, password reset revocation, expiry, signed-cookie tampering and
  malformed tokens, mismatched account/session identity.
- Authorization: owner-only history/detail/download/delete, no guest saves,
  opt-in retention, and authentication rechecked after inference.
- CSRF: missing/invalid/cross-session tokens, HTTPS same-origin, and
  POST-only mutations.
- Input and output: literal history searches, escaped HTML, disallowed
  extensions, invalid UTF-8, path-like filenames, encrypted and malformed
  PDFs, oversized compressed streams, request/form/text/page limits.
- Availability and privacy: per-IP/account rate limits, forwarded-header
  spoof rejection, busy and inference budget errors, generic error responses,
  PDF diagnostic suppression, original text not persisted by new saves.
- Model supply chain: immutable revision, per-file checksums, local-only
  loading, weights-only deserialization, actual tiny CPU PEGASUS smoke test.
- Configuration/migration: fail-closed production settings, database
  persistence and rollback, legacy schema checks.

## Local audit observations

Before: pip-audit identified 14 advisory records (including repeated IDs)
in Transformers and setuptools; a separate base-version PyTorch scan returned
five advisory records. After the upgrades, the installed runtime dependency
scan reported no known vulnerabilities across 65 auditable entries (one
CPU-suffixed PyTorch package skipped), and the separate PyTorch 2.16.0
base-version scan reported none. Bandit initially reported three medium
findings; the final run reports no unsuppressed findings, with the two
local-model exceptions noted above. This does not prove absence of
vulnerabilities or establish deployment security.

The upgraded runtime was exercised on Linux/Python 3.12 with the tiny
randomly initialized PEGASUS checkpoint (actual CPU inference and legacy
PyTorch weight deserialization). The official pinned tokenizer was also
loaded locally and its trailing EOS and 512-token window verified against
the upgraded runtime. A fresh full pretrained-weight download timed out
after approximately 22 MB of 2.28 GB; the pretrained checkpoint could not
be re-benchmarked in Phase 6. Phase 4's successful real-model benchmark
used the older dependencies and must not be represented as a Phase 6 result.
Re-run `prepare-model` and `benchmark-model` in the deployment environment.

The original historical repository commits may still contain exposed data
and a hardcoded signing secret. Phase 6 does not rewrite Git history or
rotate external credentials. Use a new signing secret, assess and reset
affected accounts, and obtain separate approval for history cleanup. No
independent DAST scan, production load test, real Redis connection, or
third-party code review was performed.

### Final test result

118 passing tests (22 more than Phase 5), including the real tiny CPU model;
no failed or skipped tests. Two dependency SWIG deprecation warnings were
reported. Coverage.py measured 91% combined statement/branch coverage across
the first-party Python application (761 statements and 194 branches).
The security module reached 99%, summary routes 97%, and history service
100% combined coverage. Dependency metadata consistency was also checked
for the 66 runtime environment packages; no unsatisfied requirements were
found. Coverage is a measure of execution, not proof of correct security
behavior.

> Phase 8 discovered the full legacy checkpoint is incompatible with PyTorch 2.16's weights-only mode. The adapter now requires a pinned SafeTensors checkpoint instead, without enabling unsafe deserialization. See [release validation](phase-8-release.md).
