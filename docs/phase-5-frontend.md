# Phase 5 — professional frontend and user experience

## Interface

Shortex now uses a consistent, responsive, light document-workspace design
with a navy/teal visual identity and the Shortex name. It uses Flask/Jinja,
semantic HTML, local CSS and a small local JavaScript file. No frontend
framework, external fonts, analytics or third-party scripts are required.
The existing logo/image assets are retained in repository history; the new
header uses a lightweight CSS wordmark.

- Landing: a clearly labeled illustrative document-to-summary example and
  real workspace/account links.
- Login and registration: consistent labeled forms, privacy guidance and
  guest access.
- Workspace: text/PDF/TXT input, file precedence and size/page limits, live
  pasted-text counts, clear input, three length choices, an indeterminate
  processing status, output copy/TXT download, word/character metrics and
  exact UTF-8 SHA-256 fingerprints.
- History: owner-scoped literal summary search, pagination, sorting, details,
  authorized TXT export, and explicit confirmation for individual and bulk
  deletion. Search is submitted with CSRF-protected POST, including filtered
  pagination, so private search text is not included in the URL.
- Errors: consistent template for HTTP/CSRF errors; database and unexpected
  errors retain the earlier minimal safe fallback to avoid rendering failures.
- Accessibility: native controls, labels, fieldset/legend, visible keyboard
  focus, skip link, status/alert announcements, responsive layout and reduced
  motion. This is an accessibility-oriented implementation, not a formal
  WCAG certification or screen-reader audit.

## Length selection, metrics and privacy

Short, medium and long apply approximately one-third, two-thirds and the
full configured final-generation token cap (defaults: 21, 42, and 64).
Intermediate chunk generation retains the operator's full configured cap,
so the selected length does not reduce input coverage. Actual output length
may be smaller; this is not a guarantee of compression or accuracy.
The public workspace defaults to medium; the direct benchmark retains the
Phase 4 full-cap default for reproducibility.

Word counts use whitespace splitting. Character reduction is computed from
source and output text lengths, and an increase is displayed honestly if
the generated result is longer. The source hash covers extracted/pasted
UTF-8 text, not the raw uploaded file. The summary hash covers the exact
UTF-8 output used by TXT export; it is a fingerprint, not proof of
authenticity, factuality, encryption or historical tamper resistance.
No new integrity metadata or source text is persisted in the database.
Copy/download in the unsaved workspace use browser APIs; clipboard denial
falls back to selecting the result for manual copying. Saved exports use
authenticated, owner-scoped attachment responses, with expiry and no-store
controls. Guest and signed-in summarization remain transient by default.

## Verification

Run the web-only development suite:

```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

The browser workflow is optional and uses a synthetic inference fixture and
temporary SQLite database, not the real pretrained model or your data.
In a development environment with Node.js and Python available:

```sh
npm install --no-save playwright
npx playwright install chromium
python tests/browser_preview.py
# In a second terminal, from the repository root:
node tests/browser_smoke.cjs
```

The fixture binds to localhost only and is not a production entry point.
Do not run it as your public application. Stop it after testing.
The browser test checks live word counts, length selection, clipboard copy,
TXT download, signup, opt-in save, search, protected history download,
confirmed deletion and mobile overflow. The desktop and mobile layouts were
also visually inspected at 1440×900 and 390×844 using Chromium. Browser
screenshots use synthetic inference and do not establish model performance.

The Phase 4 model benchmark remains the real pretrained checkpoint evidence.
Phase 6 will perform the dedicated testing/security validation.

### Recorded validation

- Web-only suite: 95 passed, one optional ML test skipped.
- With pinned CPU AI dependencies: 96 passed, including the tiny local
  Pegasus generation test and its new length-cap check.
- Chromium browser smoke workflow: passed, with synthetic inference and
  temporary SQLite data. Desktop and mobile visual review completed.
- The full pretrained checkpoint was not re-downloaded in Phase 5.
