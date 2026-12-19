"""Bounded hierarchical summarization, independent of Flask and PyTorch."""
import math
import threading
import time
from dataclasses import dataclass


class InferenceError(Exception):
    """Internal inference error; never expose downstream exception details."""


class InputLimit(InferenceError):
    pass


class InferenceBusy(InferenceError):
    pass


class InferenceUnavailable(InferenceError):
    pass


class InferenceBudgetExceeded(InferenceError):
    pass


@dataclass(frozen=True)
class InferenceSettings:
    max_input_tokens: int = 16384
    max_new_tokens: int = 64
    num_beams: int = 2
    max_calls: int = 48
    timeout_seconds: int = 300
    cpu_threads: int = 2

    def __post_init__(self):
        bounds = {
            "max_input_tokens": (512, 32768), "max_new_tokens": (16, 128),
            "num_beams": (1, 4), "max_calls": (1, 96),
            "timeout_seconds": (1, 900), "cpu_threads": (1, 8),
        }
        for key, (low, high) in bounds.items():
            value = getattr(self, key)
            if type(value) is not int or not low <= value <= high:
                raise ValueError(f"Invalid inference setting: {key}")


@dataclass(frozen=True)
class InferenceResult:
    text: str
    input_tokens: int
    source_chunks: int
    generation_calls: int
    elapsed_seconds: float


LENGTH_CHOICES = {"short": "Short", "medium": "Medium", "long": "Long"}


def length_cap(max_tokens, length):
    """The selected final-output cap never exceeds the operator's budget."""
    if length not in LENGTH_CHOICES:
        raise ValueError("Select a valid summary length.")
    return max(1, max_tokens * {"short": 1, "medium": 2, "long": 3}[length] // 3)


class Summarizer:
    """One lazy-loaded backend per service and one active call at a time."""

    def __init__(self, loader, settings=None, clock=time.monotonic):
        self.settings = settings or InferenceSettings()
        self._loader = loader
        self._backend = None
        self._lock = threading.Lock()
        self._clock = clock
        self._retry_after = 0

    def _load(self):
        if self._backend is None:
            if self._clock() < self._retry_after:
                raise InferenceUnavailable("Model temporarily unavailable")
            try:
                self._backend = self._loader(self.settings)
            except Exception:
                self._retry_after = self._clock() + 30
                raise InferenceUnavailable("Model temporarily unavailable") from None
        return self._backend

    def summarize(self, text, length="long"):
        final_cap = length_cap(self.settings.max_new_tokens, length)
        if not self._lock.acquire(blocking=False):
            raise InferenceBusy("Inference already running")
        start = self._clock()
        try:
            backend = self._load()
            # Do not truncate: every original token is either processed or the
            # request is explicitly rejected.
            tokens = backend.encode(text)
            if not tokens:
                raise InputLimit("No usable tokens")
            if len(tokens) > self.settings.max_input_tokens:
                raise InputLimit("Token limit exceeded")
            size = backend.input_capacity
            if type(size) is not int or size <= self.settings.max_new_tokens + 1:
                raise InferenceUnavailable("Invalid model token capacity")
            token_count = len(tokens)
            source_chunks = math.ceil(token_count / size)
            calls = 0
            deadline = start + self.settings.timeout_seconds

            # Reject a known-impossible initial pass before generating anything.
            if source_chunks > self.settings.max_calls:
                raise InferenceBudgetExceeded("Input needs too many generation calls")

            def generate(ids, cap=None):
                nonlocal calls
                remaining = deadline - self._clock()
                if calls >= self.settings.max_calls or remaining <= 0:
                    raise InferenceBudgetExceeded("Inference budget exhausted")
                calls += 1
                result = (backend.generate(ids, remaining) if cap is None or cap == self.settings.max_new_tokens
                          else backend.generate(ids, remaining, max_new_tokens=cap))
                if self._clock() >= deadline:
                    raise InferenceBudgetExceeded("Inference budget exhausted")
                if not isinstance(result, str) or not result.strip():
                    raise InferenceUnavailable("Model returned no summary")
                return result.strip()

            while True:
                if len(tokens) <= size:
                    final = generate(tokens, final_cap)
                    return InferenceResult(final, token_count, source_chunks, calls, self._clock() - start)
                parts = [generate(tokens[i:i + size]) for i in range(0, len(tokens), size)]
                reduced = backend.encode("\n".join(parts))
                # Strict progress prevents cycles, repeated calls, or dropping
                # unprocessed chunks if a model produces unexpectedly long output.
                if not reduced or len(reduced) >= len(tokens):
                    raise InferenceBudgetExceeded("Unable to reduce intermediate summaries")
                tokens = reduced
        finally:
            self._lock.release()
