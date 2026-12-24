"""SHA-256 of files, texts and data: the base of every cache key and fingerprint.

Nothing has a default: a key computed another way is another key, and a finished video would look out of date
(and could be paid again). Callers that keep a short key slice the result.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def sha256_stream(path: Path) -> str:
    """:func:`sha256_file` read by blocks, for files too large to hold in memory."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def sha256_json(data: object, *, ensure_ascii: bool, sort_keys: bool, default: Callable[[Any], Any] | None) -> str:
    """The hash of ``json.dumps`` of ``data``; ``default`` says what to do with what JSON cannot hold."""
    return sha256_text(json.dumps(data, ensure_ascii=ensure_ascii, sort_keys=sort_keys, default=default))
