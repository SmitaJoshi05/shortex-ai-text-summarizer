# Phase 4 — model and inference improvements

## What changed

Shortex still uses Google's pretrained English-language abstractive summarizer
[PEGASUS-XSum](https://huggingface.co/google/pegasus-xsum), pinned to revision
[8d8ffc158a3bee9fbb03afacdfc347c823c5ec8b](https://huggingface.co/google/pegasus-xsum/tree/8d8ffc158a3bee9fbb03afacdfc347c823c5ec8b).
It is not a custom-trained model or an external hosted inference service.

The web application factory initializes a lightweight inference service. No
PyTorch import, model download or model initialization is required at web
startup. An explicit operator command prepares the checkpoint. The first
summarization request loads the cached model once per app/process; later
requests reuse it. A failed cold load is retried after a 30-second cooldown.
Generation runs on CPU in evaluation and inference mode with a bounded number
of threads, beams, input tokens, output tokens, and model calls.

The official snapshot uses PyTorch weights rather than safetensors. The
service selects the immutable revision and expected files, verifies the
checkpoint SHA-256 against the pinned LFS digest, uses the framework's
weights-only loader, and never executes remote model code. The cache must
remain operator-controlled. Runtime model lookup and loading are local-only.
No input document content is sent to Hugging Face or another inference API.

## Installation and preparation

Use Python 3.12 in a virtual environment. Install the official CPU PyTorch
wheel first on Linux/Windows, then the remaining dependencies:

```sh
python -m pip install torch==2.16.0 --index-url https://download.pytorch.org/whl/cpu
python -m pip install -r requirements.txt
```

On macOS, use the platform-supported PyTorch wheel and the same requirements
file. The repository's web-only development/test dependencies are still
available with `python -m pip install -r requirements-dev.txt`. AI-only
dependencies are pinned in `requirements-ai.txt`. This is a tested set of
direct dependency versions, not a hashed transitive lockfile.

Configure the Phase 2/3 secret and database environment variables first.
Download the pinned checkpoint once, before serving users:

```sh
flask --app app:create_app prepare-model
flask --app app:create_app run
```

The pretrained weight file alone is approximately 2.28 GB. Allow additional
disk and RAM for dependencies, cached weights, model tensors, and inference.
CPU performance depends on hardware. Use the configured persistent cache
directory (default `instance/model_cache`) and do not commit model files.
For deployment, provision the cache in advance and keep it read-only to
untrusted users. A missing or corrupt cache is an explicit service failure;
requests do not silently download or switch to another model.

## Long documents and bounds

The pinned checkpoint has a 512-token encoder limit. The adapter derives its
usable input capacity from the actual tokenizer and checkpoint, reserving
special-token space. It tokenizes without truncation and partitions the
original token sequence into non-overlapping contiguous chunks. Each chunk
is summarized and the intermediate summaries are summarized again until
the remaining text fits a single generation window. Reduction must make
strict progress; the service returns an error rather than returning an
unfinished or silently truncated result.

| Environment variable | Default | Purpose |
| --- | ---: | --- |
| SHORTEX_MODEL_MAX_INPUT_TOKENS | 16384 | Total source token ceiling |
| SHORTEX_MODEL_MAX_NEW_TOKENS | 64 | Generated tokens per model call |
| SHORTEX_MODEL_NUM_BEAMS | 2 | Deterministic beam search width |
| SHORTEX_MODEL_MAX_CALLS | 48 | Maximum generation calls per request |
| SHORTEX_MODEL_TIMEOUT_SECONDS | 300 | Soft total inference time budget |
| SHORTEX_MODEL_CPU_THREADS | 2 | Intra-op CPU thread limit |

The original upload, PDF page and character limits remain in effect.
The app returns a validation error for over-limit source tokens and a
service-unavailable response for exhausted compute budgets, unavailable
weights or busy inference. No failed/partial result is stored. Phase 3
opt-in persistence and original-text privacy remain unchanged.

The app uses a nonblocking process-local gate for extraction/inference and
the service also guards direct model calls. Configure one model-serving
worker for modest hardware; every additional worker loads another copy.
The deadline is checked before/after generation and passed to PyTorch's
generation loop via `max_time`. It is **not** a hard wall-clock cancellation
mechanism: a model load, parsing operation or ongoing compute step can
exceed it before returning. For production, use externally enforced worker
timeouts and resource limits and coordinate those with the configured
inference budget. Distributed queuing is not implemented.

Hierarchical abstractive summarization is lossy, even if all input tokens
are processed. Chunk boundaries can split sentences, and details may be
lost across reduction rounds. Pegasus-XSum can hallucinate, omit context,
or produce inaccurate output; it is optimized for English news summaries.
Review the generated text. No compression-accuracy or factuality guarantee
is claimed.

## Verification and benchmarking

Run the web and inference-control tests without model dependencies:

```sh
python -m pytest -q
```

With the AI dependencies installed, the optional tiny PEGASUS smoke test
uses randomly initialized local weights and a small synthetic tokenizer.
It exercises the actual CPU generation adapter, not pretrained summary
quality. The tests cover lazy loading, cold-start failure and retry, full
source-token coverage, multi-round reduction, budget enforcement, concurrent
call rejection, recovery, offline pinned loading and checksum validation.

Run the real model benchmark after preparation:

```sh
flask --app app:create_app benchmark-model
```

The command uses fixed fictional, non-private text for a short and a
multi-chunk document. It reports input tokens, number of source chunks,
generation calls, elapsed seconds, input characters and output characters.
The first measurement includes model loading and digest verification; the
second is warm. These are timing/size observations, not accuracy metrics or
representative production performance.

### Recorded local validation

On the Linux Python 3.12 test environment, the official CPU PyTorch 2.9.1+cpu,
Transformers 4.57.6 and SentencePiece 0.2.1 packages installed and imported
successfully. The complete test suite passed (82 tests, including the actual
CPU tiny-model smoke test). The pinned pretrained checkpoint was downloaded;
the runtime verified the LFS SHA-256 and generated both synthetic summaries.

| Synthetic input | Input tokens | Source chunks | Generation calls | Elapsed (s) | Input chars | Output chars |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Short (cold) | 47 | 1 | 1 | 42.240 | 292 | 126 |
| Long (warm) | 1036 | 3 | 4 | 32.305 | 6570 | 73 |

These are single-run measurements, not benchmark averages or accuracy
metrics. The loader emitted warnings for the old checkpoint's missing
encoder/decoder sinusoidal positional embeddings (the Transformers Pegasus
implementation deterministically initializes these fixed, non-trainable
tables) and the generation library noted the equivalent zero minimum-length
settings. Both runs succeeded. No custom training was performed.

> Phase 5 adds optional per-request final output caps. The benchmark command preserves the full configured cap; see [Phase 5 frontend](phase-5-frontend.md).

> Phase 6 supersedes the original dependency versions and verifies all
> selected model artifacts, not just weights. The Phase 4 timings are
> historical measurements on the earlier runtime. See
> [Phase 6 validation](phase-6-security-validation.md).

> Phase 8 replaces the legacy checkpoint with a pinned SafeTensors conversion from the model repository's open conversion-bot PR 18. Re-run prepare-model with the new release; the legacy revision is historical only. See [release validation](phase-8-release.md).
