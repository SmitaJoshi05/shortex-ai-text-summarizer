# Web routes and form contract

Shortex uses Flask/Jinja server-rendered pages and HTML forms, not a public
JSON summarization REST API. Only the health endpoints return JSON. A client
must maintain its session cookie and current CSRF token for unsafe requests.
The application accepts multipart form input for summarization; other forms
use application/x-www-form-urlencoded. Production HTTPS also enforces
same-origin CSRF referer checks.

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| GET | / | Anyone | Landing |
| GET, POST | /signup | Anyone | Register; POST fields email, password |
| GET, POST | /login | Anyone | Sign in; POST fields email, password |
| POST | /logout | Session | Revoke current session, redirect home |
| GET, POST | /summarize | Anyone | Workspace and inference; form below |
| GET, POST | /dashboard | Authenticated | Paginated history; GET page/order; POST search/page/order |
| GET | /history/&lt;id&gt; | Owner only | Saved summary detail |
| GET | /history/&lt;id&gt;/download | Owner only | TXT attachment |
| POST | /delete_summary/&lt;id&gt; | Owner only | Delete one summary; confirm=yes |
| POST | /delete_history | Authenticated | Delete own history; confirm=yes |
| GET | /healthz | Anyone | JSON liveness, 200 |
| GET | /readyz | Anyone | JSON dependency/cache presence readiness, 200 or 503 |

## Summarization form

| Field | Values |
| --- | --- |
| csrf_token | Current token issued by the form; required |
| text | Pasted text, maximum 50,000 characters by default |
| file | Optional multipart UTF-8 TXT or PDF, max 5 MiB; file takes precedence |
| length | short, medium (default), long; configurable token caps, not guaranteed length |
| save_summary | yes only when signed in; absent by default |
| retention | 30 (default), 90 or forever when saving |

The default model input budget is 16,384 tokens and 48 generation calls,
512-token encoder context (one EOS token reserved). The aggregate request
size is capped at 6 MiB. Errors are returned as HTML with sanitized messages;
successful inference returns the rendered workspace and results. A request
must not be treated as saved unless the confirmed save succeeds. Browser
navigation redirects unauthenticated users to login for protected pages.

| Typical status | Meaning |
| --- | --- |
| 200 | Page/result successfully rendered |
| 302 | Authentication/navigation redirect or successful deletion |
| 400 | Invalid form/input/CSRF, invalid host or unsupported file |
| 401 | Invalid login |
| 403 | Session expired/revoked during inference when save requested |
| 404 | Unknown or not-owned history item/page |
| 405 | Unsupported method (e.g., GET deletion) |
| 413 | Request body too large |
| 429 | Rate limit exceeded |
| 503 | Model busy/unavailable, resource budget, storage or readiness failure |

Do not send real account information to an untrusted instance. For supported
deployment configuration see [deployment](phase-7-deployment.md). The operator
CLI includes prepare-model, benchmark-model, purge-expired-summaries and
reset-password (interactive). No public endpoint exposes model preparation,
password reset, SQL queries or retention purge.
