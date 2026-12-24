"""What the app remembers: its working folder (``app.json``) and the engine settings (``settings.json``).

Both live in ``~/Library/Application Support/Video Generator/`` (another
folder with ``VIDEO_GEN_APP_SUPPORT``, used by the tests and the smoke test),
never in the working folder: the working folder only holds the runs, the logs
and imported files, so it can be shared or moved without leaking anything.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from ..core.config import Settings, app_support_dir, load_app_settings, settings_to_json

APP_NAME = "Video Generator"
APP_CONFIG = "app.json"
SETTINGS = "settings.json"
#: Always the working folder's own sub-folders in the app: never stored.
_NOT_STORED = ("output_dir", "temp_dir")


def support_dir() -> Path:
    """Folder of ``app.json`` and ``settings.json`` (see :func:`config.app_support_dir`)."""
    return app_support_dir()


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
    #: The stored caption font followed the default change to Titan One (#322), once.
    caption_font_migrated: bool = False
    #: The reading speed threshold stored by an older version was moved to the new default once (#298).
    reading_limit_migrated: bool = False
    #: Same for the old, too quiet, levels of the background music (#327).
    music_level_migrated: bool = False
    #: Themes moved from Haiku to Sonnet once (#438).
    suggest_model_migrated: bool = False
    #: The hook went from 9 to 12 words once (#442).
    hook_words_migrated: bool = False
    #: The stored Sonnet 5.5 models moved to 5.6 once (#453).
    sonnet_model_migrated: bool = False
    #: The version that has already explained the question of the keychain (#419).
    keychain_notice_version: str = ""
    #: The last version whose window loaded.
    started_version: str = ""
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


#: Every setting that named Sonnet 5.5 by default (section, key).
_SONNET_SETTINGS = (
    ("llm", "model"),
    ("llm", "suggest_model"),
    ("review", "model"),
    ("hook", "model"),
    ("titles", "model"),
    ("factcheck", "model"),
)


def migrate_settings() -> None:
    """Follow defaults Louis chose to change: ``settings.json`` holds every value, the old defaults too.

    Caption font (#322), reading speed threshold (#298), music level (#327), themes model (#438),
    hook length (#442) and Sonnet 5.6 (#453).
    Each is moved once, so that choosing the old value again afterwards is kept.
    """
    config = load_config()
    done = (config.caption_font_migrated, config.reading_limit_migrated, config.music_level_migrated)
    if all(done) and (config.suggest_model_migrated and config.hook_words_migrated and config.sonnet_model_migrated):
        return
    try:
        data = stored_settings_data()
    except (OSError, ValueError):
        return  # unreadable settings are reported by their readers; tried again at the next start
    captions = data.get("captions")
    changed = False
    if isinstance(captions, dict):
        if not config.caption_font_migrated and captions.get("font") == "Montserrat":
            captions["font"] = "Titan One"
            changed = True
        if not config.reading_limit_migrated and captions.get("max_cps") == 20:
            captions["max_cps"] = 30.0
            changed = True
    assembler = data.get("assembler")
    if not config.music_level_migrated and isinstance(assembler, dict):
        ducking = assembler.get("ducking")
        for holder, name, old, new in (
            (assembler, "music_volume", 0.15, 0.3),
            (ducking, "threshold", 0.05, 0.1),
            (ducking, "ratio", 8.0, 3.0),
        ):
            if isinstance(holder, dict) and holder.get(name) == old:
                holder[name] = new
                changed = True
    llm = data.get("llm")
    if not config.suggest_model_migrated and isinstance(llm, dict) and llm.get("suggest_model") == "claude-haiku-5-5":
        llm["suggest_model"] = "claude-sonnet-5-6"
        changed = True
    config.suggest_model_migrated = True
    project = data.get("project")
    if not config.hook_words_migrated and isinstance(project, dict) and project.get("max_hook_words") == 9:
        project["max_hook_words"] = 12
        changed = True
    config.hook_words_migrated = True
    if not config.sonnet_model_migrated:
        for section, name in _SONNET_SETTINGS:
            holder = data.get(section)
            if isinstance(holder, dict) and holder.get(name) == "claude-sonnet-5-5":
                holder[name] = "claude-sonnet-5-6"
                changed = True
    config.sonnet_model_migrated = True
    if changed:
        write_json_atomic(settings_path(), data)
    config.caption_font_migrated = config.reading_limit_migrated = config.music_level_migrated = True
    save_config(config)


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
