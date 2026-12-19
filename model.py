"""Offline PEGASUS adapter. Importing this module loads no ML dependencies."""
import hashlib
from pathlib import Path

from services.inference import InferenceSettings, Summarizer

MODEL_ID = "google/pegasus-xsum"
# The upstream weights are legacy pickle. Use the immutable SafeTensors
# conversion from the model repository's Hugging Face conversion-bot PR 18.
# All six tokenizer/config blobs are identical to the upstream revision.
UPSTREAM_MODEL_REVISION = "8d8ffc158a3bee9fbb03afacdfc347c823c5ec8b"
MODEL_REVISION = "1eca781d492142269d5309ac0609e57374a22fcf"
MODEL_WEIGHTS_SHA256 = "ccc76e00b60145e96296e333de37018b4cdf2d8416da27f534f064abf5368c0b"
# Pinned metadata and LFS weights are verified before any local model loading.
MODEL_FILE_HASHES = {
    "model.safetensors": MODEL_WEIGHTS_SHA256,
    "config.json": "c82545efd1e8fe9039ca7b1910b988e47645b49809e9d09567ffd8e4c3b82336",
    "generation_config.json": "e41d22e38d7d9b7d0bf472f116c734b623ce6e214320c1ecd811973b19db7a9c",
    "special_tokens_map.json": "09059cedc26bc46bc09a52f05b92d4922e11917e87f3b92059bb1a63a59ab2c4",
    "spiece.model": "0015189ef36359283fec8b93cf6d9ce51bca37eb1101defc68a53b394913b96c",
    "tokenizer.json": "c6f9dba7e9828e578b18bcf3846d7529ee42509588ea35f6d6290147d5948c86",
    "tokenizer_config.json": "67257ad202773bc101e2559e736a2c21cf53e21a0cb82a5217c3c25d1fe05398",
}
MODEL_FILES = tuple(MODEL_FILE_HASHES)



def model_snapshot(cache_dir, *, local_only=True):
    from huggingface_hub import snapshot_download

    snapshot = snapshot_download(
        repo_id=MODEL_ID,
        revision=MODEL_REVISION,
        cache_dir=str(cache_dir),
        allow_patterns=list(MODEL_FILES),
        local_files_only=local_only,
    )
    for filename, expected in MODEL_FILE_HASHES.items():
        try:
            with (Path(snapshot) / filename).open("rb") as artifact:
                actual = hashlib.file_digest(artifact, "sha256").hexdigest()
        except OSError:
            raise RuntimeError("Model snapshot is incomplete.") from None
        if actual != expected:
            raise RuntimeError("Model snapshot integrity verification failed.")
    return snapshot


class PegasusBackend:
    """CPU inference with a pinned local model and explicit generation limits."""

    def __init__(self, snapshot, settings):
        import torch
        from transformers import AutoTokenizer, PegasusForConditionalGeneration

        torch.set_num_threads(settings.cpu_threads)
        self.torch = torch
        self.settings = settings
        # Both loaders use only the digest-verified pinned local snapshot.
        self.tokenizer = AutoTokenizer.from_pretrained(  # nosec B615
            str(snapshot), use_fast=True, local_files_only=True, trust_remote_code=False,
        )
        self.model = PegasusForConditionalGeneration.from_pretrained(  # nosec B615
            str(snapshot), local_files_only=True, weights_only=True, use_safetensors=True,
        )
        self.model.to("cpu")
        self.model.eval()
        # Derive context capacity from the checkpoint AND tokenizer; reserve
        # space for EOS and any other model-required special tokens.
        window = min(
            self.model.config.max_position_embeddings, self.tokenizer.model_max_length,
        )
        # PEGASUS uses one trailing EOS. Transformers 5 removed the old
        # build_inputs_with_special_tokens API from fast tokenizers.
        if self.tokenizer.eos_token_id is None or self.tokenizer.num_special_tokens_to_add(pair=False) != 1:
            raise RuntimeError("Unexpected PEGASUS tokenizer special-token layout.")
        self.input_capacity = int(window) - 1

    def encode(self, text):
        return self.tokenizer.encode(
            text, add_special_tokens=False, truncation=False, verbose=False,
        )

    def generate(self, ids, remaining_seconds, *, max_new_tokens=None):
        if not ids or len(ids) > self.input_capacity:
            raise ValueError("Invalid generation window")
        prepared = [*ids, self.tokenizer.eos_token_id]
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
