"""Content metadata computed in-memory, not persisted."""
from hashlib import sha256


def text_digest(text):
    return sha256(text.encode("utf-8")).hexdigest()


def describe_result(source, summary):
    return {
        "source_words": len(source.split()),
        "summary_words": len(summary.split()),
        "source_chars": len(source),
        "summary_chars": len(summary),
        "reduction": round((1 - len(summary) / len(source)) * 100, 1) if source else 0,
        "source_digest": text_digest(source),
        "summary_digest": text_digest(summary),
    }
