import threading
from dataclasses import replace

import pytest

import app as application
from db import Summary
from services.inference import (
    InferenceBudgetExceeded, InferenceBusy, InferenceResult, InferenceSettings,
    InferenceUnavailable, InputLimit, Summarizer,
)
from test_security import app, client, post, signup


class FakeBackend:
    input_capacity = 64

    def __init__(self):
        self.calls = []

    def encode(self, text):
        return text.split()

    def generate(self, ids, remaining_seconds):
        assert 0 < len(ids) <= self.input_capacity
        assert remaining_seconds > 0
        self.calls.append(list(ids))
        return " ".join(ids[:4])


BASE = InferenceSettings(max_input_tokens=512, max_new_tokens=16, max_calls=48)


def engine(backend, settings=BASE, clock=None):
    kwargs = {"clock": clock} if clock else {}
    return Summarizer(lambda _: backend, settings, **kwargs)


def test_lazy_loading_and_reuse():
    loads = []
    backend = FakeBackend()
    summarizer = Summarizer(lambda options: loads.append(options) or backend, BASE)
    assert not loads
    assert summarizer.summarize("hello world").text == "hello world"
    assert summarizer.summarize("another document").text == "another document"
    assert loads == [BASE]
    assert len(backend.calls) == 2


def test_short_document_single_call():
    backend = FakeBackend()
    result = engine(backend).summarize("one two three four five")
    assert result.text == "one two three four"
    assert result.input_tokens == 5
    assert result.source_chunks == result.generation_calls == 1


def test_full_long_document_coverage_and_reduction():
    backend = FakeBackend()
    original = [f"token{i}" for i in range(200)]
    result = engine(backend).summarize(" ".join(original))
    assert [token for chunk in backend.calls[:4] for token in chunk] == original
    assert result.input_tokens == len(original)
    assert result.source_chunks == 4
    assert result.generation_calls == 5


def test_multi_round_reduction():
    class SlowerReducer(FakeBackend):
        def generate(self, ids, remaining_seconds):
            super().generate(ids, remaining_seconds)
            return " ".join(ids[:max(1, len(ids) // 2)])
    backend = SlowerReducer()
    result = engine(backend).summarize(" ".join(str(i) for i in range(512)))
    assert result.generation_calls > result.source_chunks + 1
    assert all(len(chunk) <= 64 for chunk in backend.calls)


def test_token_limit_and_blank_input_rejected_before_generation():
    backend = FakeBackend()
    summarizer = engine(backend)
    with pytest.raises(InputLimit):
        summarizer.summarize("x " * 513)
    with pytest.raises(InputLimit):
        summarizer.summarize("    ")
    assert backend.calls == []


def test_exact_capacity_does_not_create_extra_chunk():
    backend = FakeBackend()
    result = engine(backend).summarize("x " * 64)
    assert result.source_chunks == result.generation_calls == 1


@pytest.mark.parametrize("limit", [1, 2])
def test_call_budget_stops_without_partial_success(limit):
    backend = FakeBackend()
    summarizer = engine(backend, replace(BASE, max_calls=limit))
    with pytest.raises(InferenceBudgetExceeded):
        summarizer.summarize("x " * 100)
    assert len(backend.calls) <= limit


def test_nonshrinking_intermediates_fail_closed():
    class Repeater(FakeBackend):
        def generate(self, ids, remaining_seconds):
            super().generate(ids, remaining_seconds)
            return " ".join(ids)
    with pytest.raises(InferenceBudgetExceeded):
        engine(Repeater()).summarize("x " * 100)


def test_empty_generation_is_not_returned():
    backend = FakeBackend()
    backend.generate = lambda *_: ""
    with pytest.raises(InferenceUnavailable):
        engine(backend).summarize("source")


def test_deadline_checked_after_generation():
    now = [0.]
    backend = FakeBackend()

    def slow(ids, remaining):
        now[0] += 2
        return "result"
    backend.generate = slow
    summarizer = engine(backend, replace(BASE, timeout_seconds=1), clock=lambda: now[0])
    with pytest.raises(InferenceBudgetExceeded):
        summarizer.summarize("valid")


def test_loader_failure_cooldown_and_retry():
    now = [0.]
    attempts = []

    def loader(_):
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("private downstream error")
        return FakeBackend()

    summarizer = Summarizer(loader, BASE, clock=lambda: now[0])
    with pytest.raises(InferenceUnavailable, match="Model temporarily unavailable") as failure:
        summarizer.summarize("input")
    assert "private" not in str(failure.value)
    with pytest.raises(InferenceUnavailable):
        summarizer.summarize("input")
    assert len(attempts) == 1
    now[0] = 31
    assert summarizer.summarize("input").text == "input"
    assert len(attempts) == 2


def test_concurrent_calls_rejected_and_slot_released():
    entered, release = threading.Event(), threading.Event()
    backend = FakeBackend()

    def wait_for_release(ids, remaining):
        entered.set()
        assert release.wait(5)
        return "result"

    backend.generate = wait_for_release
    summarizer = engine(backend)
    results = []
    thread = threading.Thread(target=lambda: results.append(summarizer.summarize("first")))
    thread.start()
    try:
        assert entered.wait(5)
        with pytest.raises(InferenceBusy):
            summarizer.summarize("second")
    finally:
        release.set()
        thread.join(5)
    assert results[0].text == "result"
    assert summarizer.summarize("third").text == "result"


def test_generation_failure_releases_lock():
    backend = FakeBackend()
    original = backend.generate
    def fail(*_):
        raise RuntimeError("private source")
    backend.generate = fail
    summarizer = engine(backend)
    with pytest.raises(RuntimeError):
        summarizer.summarize("source")
    backend.generate = original
    assert summarizer.summarize("safe").text == "safe"


@pytest.mark.parametrize("setting,value", [("num_beams", 0), ("max_calls", 1000),
                                         ("max_new_tokens", 512), ("cpu_threads", True)])
def test_invalid_config(setting, value):
    with pytest.raises(ValueError):
        replace(BASE, **{setting: value})


@pytest.mark.parametrize("error,status,expected", [
    (InputLimit, 400, b"token limit"),
    (InferenceBudgetExceeded, 503, b"inference budget"),
    (InferenceBusy, 503, b"busy"),
    (InferenceUnavailable, 503, b"temporarily unavailable"),
])
def test_web_failure_is_sanitized_and_not_saved(app, client, monkeypatch, error, status, expected):
    signup(client)
    def fail(_):
        raise error("synthetic secret")
    monkeypatch.setattr(application, "summarize_text", fail)
    response = post(client, "/summarize", {"text": "source", "save_summary": "yes"})
    assert response.status_code == status
    assert expected in response.data
    assert b"synthetic secret" not in response.data
    with app.app_context():
        assert Summary.query.count() == 0


def test_web_result_metrics_and_opt_in(app, client, monkeypatch):
    signup(client)
    monkeypatch.setattr(application, "summarize_text", lambda _: InferenceResult("Final summary", 100, 2, 3, 1.5))
    response = post(client, "/summarize", {"text": "source", "save_summary": "yes"})
    assert response.status_code == 200
    assert b"100 input tokens" in response.data and b"2 section" in response.data
    with app.app_context():
        assert Summary.query.one().summary == "Final summary"
        assert Summary.query.one().text is None


def test_prepare_model_is_explicit_and_benchmark_uses_synthetic_inputs(app, monkeypatch):
    import services.model_commands as commands
    downloads = []
    monkeypatch.setattr(commands, "model_snapshot", lambda *args, **kw: downloads.append(kw))
    assert downloads == []
    result = app.test_cli_runner().invoke(args=["prepare-model"])
    assert result.exit_code == 0 and downloads == [{"local_only": False}]
    class Bench:
        def summarize(self, source):
            assert "local library" in source
            return InferenceResult("Synthetic output", 3, 1, 1, .2)
    app.extensions["shortex_summarizer"] = Bench()
    result = app.test_cli_runner().invoke(args=["benchmark-model"])
    assert result.exit_code == 0
    assert "short: input_tokens=3" in result.output and "long: input_tokens=3" in result.output
    assert "Synthetic output" not in result.output
