"""Explicit operator-only download and synthetic benchmark commands."""
from pathlib import Path

import click

from model import MODEL_ID, MODEL_REVISION, model_snapshot


def register_model_commands(app):
    @app.cli.command("prepare-model")
    def prepare_model():
        """Download the pinned model to the configured cache; never send document text."""
        try:
            model_snapshot(Path(app.config["MODEL_CACHE_DIR"]), local_only=False)
        except Exception:
            raise click.ClickException("Model download failed. Check AI dependencies, network and disk space.") from None
        click.echo(f"Prepared {MODEL_ID} at revision {MODEL_REVISION}.")

    @app.cli.command("benchmark-model")
    def benchmark_model():
        """Run controlled synthetic inputs through the actual local model."""
        sentence = ("The local library installed solar panels to reduce electricity costs. "
                    "Staff measured energy consumption and reported savings to the city council. ")
        samples = (("short", sentence * 2), ("long", sentence * 45))
        engine = app.extensions["shortex_summarizer"]
        for name, source in samples:
            try:
                result = engine.summarize(source)
            except Exception:
                raise click.ClickException("Benchmark failed. Prepare the model and verify the inference budget.") from None
            click.echo(
                f"{name}: input_tokens={result.input_tokens} source_chunks={result.source_chunks} "
                f"generation_calls={result.generation_calls} seconds={result.elapsed_seconds:.3f} "
                f"input_chars={len(source)} output_chars={len(result.text)}"
            )
