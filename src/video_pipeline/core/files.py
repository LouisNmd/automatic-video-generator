"""Files of the app: safe writes, tolerant reads and the check of a folder written in a setting.

A write goes through a temporary file then a rename, so a crash never leaves half a file. Fingerprints read the
bytes of some of these files: each caller keeps its own format (newline at the end or not, parent folder created
or not), and changing one would make finished videos look out of date.
"""

from __future__ import annotations

import json
import os
import tempfile
import uuid
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel

ModelT = TypeVar("ModelT", bound=BaseModel)


def write_text_atomic(path: Path, text: str, *, make_parents: bool = False, private: bool = False) -> None:
    """Replace ``path`` with ``text`` (UTF-8).

    Args:
        make_parents: create the missing folders; without it a folder that is gone (a deleted run) stays gone.
        private: readable by the person only (0600), else the usual permissions of a new file.

    Raises:
        OSError: when the file cannot be written; ``path`` is then unchanged and no temporary file is left.
    """
    if make_parents:
        path.parent.mkdir(parents=True, exist_ok=True)
    if private:
        descriptor, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
        temporary = Path(name)
    else:
        temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def write_json_atomic(path: Path, data: Any, *, newline: bool = False, make_parents: bool = False) -> None:
    """``data`` as indented JSON (accents kept), private; ``newline`` adds one at the end of the file."""
    text = json.dumps(data, ensure_ascii=False, indent=2) + ("\n" if newline else "")
    write_text_atomic(path, text, make_parents=make_parents, private=True)


def read_json(path: Path) -> Any:
    """The content of a JSON file, or None when it is absent, unreadable or broken."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def read_model(path: Path, model: type[ModelT]) -> ModelT | None:
    """The file as a ``model``, or None when it is absent, unreadable or does not match."""
    try:
        return model.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def expand(value: str) -> Path | None:
    """The folder written in a setting (``~`` accepted), or None when the setting is empty."""
    text = value.strip()
    return Path(text).expanduser() if text else None


def check_absolute(value: str) -> str:
    """The setting itself, or a ValueError (French) when it is not an absolute path. Empty = no folder."""
    path = expand(value)
    if path is not None and not path.is_absolute():
        raise ValueError("chemin absolu attendu (par exemple /Users/vous/Musique/Bruitages ou ~/Musique)")
    return value.strip()
