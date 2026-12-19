# Security policy

This project is a portfolio application, not a certified security product.
The current remediation branch contains improved security controls, but
production readiness requires the release checklist and owner approval.

## Report a vulnerability

Please report security issues privately to the repository maintainer using
GitHub's private vulnerability reporting feature if enabled, or another
private channel agreed with the maintainer. Avoid posting credentials, database
content, exploit details or private user information in public issues.
Include affected version/commit, a minimal synthetic reproduction, impact
and remediation suggestions. Do not test against other users' deployments or
access their data without authorization. No response-time SLA is promised.

## Supported configuration

Use a new randomly generated signing secret, supported pinned runtime versions,
the immutable model revision and trusted HTTPS deployment configuration. Use
the one-worker design unless the architecture is reviewed for distributed
inference. Restrict filesystem access to databases, backups and model caches.
Configure Redis on a private network and maintain its security updates.

## Known boundaries

- The model can hallucinate and omit context; text fingerprints are not
  accuracy/authenticity claims.
- Inference and parser limits mitigate resource exhaustion, but are not a
  dedicated CPU/memory sandbox. No OCR or distributed inference queue.
- New summaries are opt-in; legacy data may include original text. Neither
  database-level encryption nor forensic erasure of backups is guaranteed.
- Historical repository commits may retain sensitive artifacts and an old
  signing secret. Removing files from the current branch does not erase
  Git history. Never reuse the old secret; review account resets and other
  exposure independently. History cleanup requires explicit owner approval.
- Scanners report known findings only. Independent penetration testing and
  continuous infrastructure assessment are separate activities.

See [security validation](docs/phase-6-security-validation.md),
[deployment](docs/phase-7-deployment.md) and [release checks](docs/phase-8-release.md).
