# Phase 8 — portfolio release validation

Status: remediation branch prepared for maintainer review; no merge, release
tag, registry publication or public deployment is implied. Results below
describe the tested commits and environment, not a certification.

## Verification evidence

| Check | Outcome |
| --- | --- |
| Complete regression suite with real Redis and tiny actual PEGASUS | 130 passed; two dependency deprecation warnings |
| Combined statement/branch coverage | 91% in Phase 7; Phase 8 CI passed the unchanged 85% gate |
| Independent Gunicorn processes sharing Redis counters | Passed |
| Bandit / pip-audit | Passed |
| Fresh application, Redis and Caddy image build | Passed |
| Compose non-root, private Redis and certificate-verified HTTPS smoke | Passed |
| Trivy on each deployed image | Passed fixable HIGH/CRITICAL gate |
| Actual web UI screenshots | Captured with synthetic fixture |
| Full verified pretrained model, offline CPU generation | Passed on short and multi-window text |

The [successful CI run](https://github.com/SmitaJoshi05/shortex-ai-text-summarizer/actions/runs/50491925943)
tested commit `8d8a4c868b26eb490abca9b04a4a6f6af9e01441`.
Earlier runs exposed fixable Alpine BusyBox and compiled Caddy Go dependency
advisories. Both infrastructure images now apply OS package fixes during
build; Caddy stock modules are rebuilt with Go 1.27.5 and pinned patched
direct modules. The app uses a Debian 13 slim Python base with OS upgrades.
Go's public checksum service validates resolved modules during the build,
but the build does not provide a complete committed transitive Go lockfile.
CI still reports unfixable HIGH/CRITICAL findings for review, and its scanner
gate is not evidence that every vulnerability is absent. Rebuild and scan
regularly. Image tags and system package updates are not immutable digests.

## Actual model validation

The original Google checkpoint revision
`8d8ffc158a3bee9fbb03afacdfc347c823c5ec8b` contains a legacy, non-zip
PyTorch checkpoint. Its downloaded SHA-256 matched, but PyTorch 2.16.0
rejected loading in weights-only mode. Rather than disable safe loading,
the adapter now accepts only the SafeTensors artifact at immutable commit
`1eca781d492142269d5309ac0609e57374a22fcf` of the
[unmerged automated conversion PR](https://huggingface.co/google/pegasus-xsum/discussions/18).
The six metadata files have the same Git blob IDs as the original revision.
The full 2,275,264,548-byte SafeTensors checkpoint matched expected SHA-256
`ccc76e00b60145e96296e333de37018b4cdf2d8416da27f534f064abf5368c0b`.
All seven pinned files were checked before inference. The conversion is
not a merged upstream release; provenance review remains an operator
responsibility. Never use unsafe pickle loading as a workaround.

Run `flask --app app:create_app prepare-model` again to prepare the new
revision. Existing old snapshots remain untouched. The following elapsed
times were observed in a single offline benchmark on an AMD EPYC 7763 CPU
execution environment using PyTorch 2.16.0 and Transformers 5.27.1:

| Sample | Input chars | Input tokens | Source windows | Generation calls | Seconds | Output chars |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Synthetic short | 292 | 47 | 1 | 1 | 41.448 | 126 |
| Synthetic long | 6570 | 1036 | 3 | 4 | 32.282 | 73 |

The short run includes initial loading/warm-up; these are single-run
observations, not comparable throughput or latency guarantees. Transformers
reported missing encoder/decoder positional embedding weights (the
implementation initializes these sinusoidal embeddings) and a generation
length configuration warning. Both inputs generated nonempty outputs.
This is functional validation, not quality evaluation: no reference
summaries, ROUGE scores, factuality or compression-accuracy claims.
Run the benchmark on the actual deployment hardware before capacity planning.

## Screenshot provenance

Landing, workspace, history and mobile captures were rendered from the
actual Flask application, with synthetic text, an ephemeral SQLite database
and an inference fixture. The fixture supplies output and timing, so the
screenshots are not evidence of benchmark quality or performance. No
private documents or actual user records were used. To regenerate, start
`python tests/browser_preview.py` from the repository root in the configured
Python environment. Then run
`node scripts/capture_preview.cjs` with Playwright and Chromium installed
(see the script for environment configuration). Stop the preview afterward.

## Maintainer release checklist

- [x] Current source remediation and verified regression suite.
- [x] Full pretrained model functional benchmark.
- [x] Fresh images and fixable vulnerability gate passed on tested code.
- [x] README, routes, architecture, screenshots and security policy.
- [ ] Confirm final pull request checks before merging.
- [ ] Rotate any historic signing secret; assess exposed historical data and
  affected accounts. The current tree removes old tracked runtime data, but
  previous commits remain. History rewrite, credential/account response and
  any data-subject response require separate maintainer authorization.
- [ ] Review any remaining image/advisory findings and secure actual deployment
  storage, backups, retention schedule and network configuration.
- [ ] Decide a project-wide license; respect existing third-party terms.
- [ ] Approve merge/release explicitly; no release tag or deployment yet.

Do not use confidential data with an unreviewed deployment. Independent
penetration testing, model quality evaluation, production load testing and
distributed inference remain outside this project's verified scope.
