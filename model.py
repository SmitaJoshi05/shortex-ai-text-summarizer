"""Offline PEGASUS adapter. Importing this module loads no ML dependencies."""
import hashlib
from pathlib import Path

from services.inference import InferenceSettings, Summarizer

MODEL_ID = "google/pegasus-xsum"
MODEL_REVISION = "8d8ffc158a3bee9fbb03afacdfc347c823c5ec8b"
MODEL_WEIGHTS_SHA256 = "f19169fbf6d5bf3b3c713cb933e40a5fa22ffdb6e0d7628309e2deabc5978e59"
# The official pinned snapshot uses PyTorch weights, not safetensors.
MODEL_FILES = (
    "config.json", "generation_config.json", "pytorch_model.bin",
    "special_tokens_map.json", "spiece.model", "tokenizer.json", "tokenizer_config.json",
)


def model_snapshot(cache_dir, *, local_only=True):
    from huggingface_hub import snapshot_download

    snapshot = snapshot_download(
        repo_id=MODEL_ID,
        revision=MODEL_REVISION,
        cache_dir=str(cache_dir),
        allow_patterns=list(MODEL_FILES),
        local_files_only=local_only,
    )
    # Verify the official LFS SHA-256 before loading the legacy PyTorch
    # checkpoint. A partial or modified cache must not reach deserialization.
    with (Path(snapshot) / "pytorch_model.bin").open("rb") as weights:
        actual = hashlib.file_digest(weights, "sha256").hexdigest()
    if actual != MODEL_WEIGHTS_SHA256:
        raise RuntimeError("Model checkpoint integrity verification failed.")
    return snapshot


class PegasusBackend:
    """CPU inference with a pinned local model and explicit generation limits."""

    def __init__(self, snapshot, settings):
        import torch
        from transformers import AutoTokenizer, PegasusForConditionalGeneration

        torch.set_num_threads(settings.cpu_threads)
        self.torch = torch
        self.settings = settings
        self.tokenizer = AutoTokenizer.from_pretrained(
            str(snapshot), use_fast=True, local_files_only=True, trust_remote_code=False,
        )
        self.model = PegasusForConditionalGeneration.from_pretrained(
            str(snapshot), local_files_only=True, weights_only=True, use_safetensors=False,
        )
        self.model.to("cpu")
        self.model.eval()
        # Derive context capacity from the checkpoint AND tokenizer; reserve
        # space for EOS and any other model-required special tokens.
        window = min(
            self.model.config.max_position_embeddings, self.tokenizer.model_max_length,
        )
        self.input_capacity = int(window) - self.tokenizer.num_special_tokens_to_add(pair=False)

    def encode(self, text):
        return self.tokenizer.encode(
            text, add_special_tokens=False, truncation=False, verbose=False,
        )

    def generate(self, ids, remaining_seconds, *, max_new_tokens=None):
        if not ids or len(ids) > self.input_capacity:
            raise ValueError("Invalid generation window")
        prepared = self.tokenizer.build_inputs_with_special_tokens(ids)
        tensor = self.torch.tensor([prepared], dtype=self.torch.long, device="cpu")
        mask = self.torch.ones_like(tensor)
        with self.torch.inference_mode():
            output = self.model.generate(
                input_ids=tensor, attention_mask=mask, do_sample=False,
                num_beams=self.settings.num_beams, max_new_tokens=max_new_tokens if max_new_tokens is not None else self.settings.max_new_tokens,
                min_new_tokens=0, max_time=remaining_seconds,
            )
        return self.tokenizer.decode(output[0], skip_special_tokens=True,
                                     clean_up_tokenization_spaces=True)


def create_summarizer(cache_dir: Path, settings: InferenceSettings):
    return Summarizer(lambda options: PegasusBackend(model_snapshot(cache_dir), options), settings)
