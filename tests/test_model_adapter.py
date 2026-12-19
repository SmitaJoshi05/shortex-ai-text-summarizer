"""Optional real ML runtime smoke tests; no pretrained download required."""
import hashlib
import sys
from types import SimpleNamespace

import pytest

import model
from services.inference import InferenceSettings


def test_snapshot_is_pinned_local_by_default_and_checks_hash(tmp_path, monkeypatch):
    weights = tmp_path / "model.safetensors"
    weights.write_bytes(b"synthetic test weights")
    metadata = tmp_path / "config.json"
    metadata.write_bytes(b"synthetic config")
    monkeypatch.setattr(model, "MODEL_FILE_HASHES", {
        f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in (weights, metadata)
    })
    calls = []
    def snapshot_download(**kwargs):
        calls.append(kwargs)
        return str(tmp_path)
    monkeypatch.setitem(sys.modules, "huggingface_hub", SimpleNamespace(snapshot_download=snapshot_download))
    assert model.model_snapshot(tmp_path) == str(tmp_path)
    assert calls[0]["revision"] == model.MODEL_REVISION
    assert calls[0]["local_files_only"] is True
    assert calls[0]["repo_id"] == "google/pegasus-xsum"
    metadata.write_bytes(b"corrupted")
    with pytest.raises(RuntimeError, match="integrity"):
        model.model_snapshot(tmp_path)


def test_real_tiny_pegasus_cpu_generation(tmp_path):
    torch = pytest.importorskip("torch")
    pytest.importorskip("transformers")
    tokenizers = pytest.importorskip("tokenizers")
    from tokenizers.models import WordLevel
    from tokenizers.pre_tokenizers import Whitespace
    from tokenizers.processors import TemplateProcessing
    from transformers import PegasusConfig, PegasusForConditionalGeneration, PreTrainedTokenizerFast

    vocabulary = {"<pad>": 0, "</s>": 1, "<unk>": 2, "solar": 3, "power": 4}
    tokenizer = tokenizers.Tokenizer(WordLevel(vocabulary, unk_token="<unk>"))
    tokenizer.pre_tokenizer = Whitespace()
    tokenizer.post_processor = TemplateProcessing(single="$A </s>", special_tokens=[("</s>", 1)])
    fast = PreTrainedTokenizerFast(tokenizer_object=tokenizer, pad_token="<pad>", eos_token="</s>",
                                   unk_token="<unk>", model_max_length=64)
    fast.save_pretrained(tmp_path)
    torch.manual_seed(7)
    config = PegasusConfig(vocab_size=len(vocabulary), d_model=16, encoder_layers=1, decoder_layers=1,
                           encoder_attention_heads=2, decoder_attention_heads=2,
                           encoder_ffn_dim=32, decoder_ffn_dim=32, max_position_embeddings=64,
                           pad_token_id=0, eos_token_id=1, decoder_start_token_id=0,
                           forced_eos_token_id=1)
    tiny = PegasusForConditionalGeneration(config)
    tiny.generation_config.forced_bos_token_id = 3
    tiny.save_pretrained(tmp_path)
    backend = model.PegasusBackend(tmp_path, InferenceSettings(max_new_tokens=16, num_beams=1))
    assert backend.model.training is False
    assert next(backend.model.parameters()).device.type == "cpu"
    ids = backend.encode("solar power solar")
    assert ids == [3, 4, 3]
    assert backend.input_capacity == 63
    result = backend.generate(ids, 5)
    assert isinstance(result, str) and "solar" in result
    shorter = backend.generate(ids, 5, max_new_tokens=4)
    assert "solar" in shorter and len(backend.encode(shorter)) <= 4

    # Even a local legacy checkpoint must not be loaded as a fallback.
    (tmp_path / "model.safetensors").rename(tmp_path / "pytorch_model.bin")
    with pytest.raises(OSError):
        model.PegasusBackend(tmp_path, InferenceSettings(max_new_tokens=16, num_beams=1))
