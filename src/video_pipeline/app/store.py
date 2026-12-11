"""What the app remembers: its working folder (``app.json``) and the engine settings (``settings.json``).

Both live in ``~/Library/Application Support/Video Generator/`` (another
folder with ``VIDEO_GEN_APP_SUPPORT``, used by the tests and the smoke test),
never in the working folder: the working folder only holds the runs, the logs
and imported files, so it can be shared or moved without leaking anything.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from ..config import Settings, load_app_settings, settings_to_json

APP_NAME = "Video Generator"
APP_CONFIG = "app.json"
SETTINGS = "settings.json"
#: Always the working folder's own sub-folders in the app: never stored.
_NOT_STORED = ("output_dir", "temp_dir")


def support_dir() -> Path:
    """``~/Library/Application Support/Video Generator`` (``~/.config/video-generator`` off macOS)."""
    forced = os.getenv("VIDEO_GEN_APP_SUPPORT", "").strip()
    if forced:
        return Path(forced).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    return Path.home() / ".config" / "video-generator"


def default_workdir() -> Path:
    return Path.home() / "Documents" / APP_NAME


def write_json_atomic(path: Path, data: Any) -> None:
    """Write ``data`` to ``path`` through a temporary file, so a crash never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


class EnteredBalance(BaseModel):
    """A balance typed from a provider's console (Claude, Gemini): the base of an estimate (#125)."""

    usd: float
    #: ISO time of the reading on the console.
    at: str


class AppConfig(BaseModel):
    """``app.json``: the app's own memory (not engine settings)."""

    #: Working folder chosen by the user (None until the first launch is done).
    workdir: str | None = None
    #: Balances typed from the consoles, by service (``claude``, ``gemini``).
    balances: dict[str, EnteredBalance] = Field(default_factory=dict)


def load_config() -> AppConfig:
    path = support_dir() / APP_CONFIG
    if not path.exists():
        return AppConfig()
    try:
        return AppConfig.model_validate_json(path.read_text(encoding="utf-8"))
    except ValueError:
        return AppConfig()


def save_config(config: AppConfig) -> None:
    write_json_atomic(support_dir() / APP_CONFIG, config.model_dump(mode="json"))


def settings_path() -> Path:
    return support_dir() / SETTINGS


def load_settings_for_app() -> Settings:
    """The engine settings as the worker will see them (defaults when nothing is stored yet)."""
    return load_app_settings(settings_path())


def stored_settings_data() -> dict[str, Any]:
    """Content of ``settings.json`` as stored (empty when nothing is stored yet)."""
    path = settings_path()
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def save_settings(data: dict[str, Any]) -> Settings:
    """Validate ``data`` with :class:`Settings` and store it, without secrets nor folders.

    Raises:
        pydantic.ValidationError: if a value is invalid (nothing is written then).
    """
    settings = Settings.model_validate(data)
    stored = settings_to_json(settings)
    for name in _NOT_STORED:
        stored.pop(name, None)
    write_json_atomic(settings_path(), stored)
    return settings
