"""Installation status (the app's ``video-gen check``): keys, ffmpeg, libass, working folder."""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from ..check import has_libass
from ..config import Settings
from ..tools import find_tool
from .keys import KEYS

Level = Literal["ok", "warning", "error"]


class Check(BaseModel):
    id: str
    label: str
    level: Level
    detail: str = ""


def _writable(folder: Path) -> bool:
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=folder, prefix=".write-test-"):
            pass
        return True
    except OSError:
        return False


def required_keys(settings: Settings) -> set[str]:
    """Keys without which a video cannot be made with these settings."""
    required = {"ANTHROPIC_API_KEY", "GEMINI_API_KEY"}
    if settings.use_elevenlabs:
        required.add("ELEVENLABS_API_KEY")
    if settings.clips.enabled:
        required.add("WAVESPEED_API_KEY" if settings.clips.provider == "wavespeed" else "SAND_API_KEY")
    return required


def installation_report(settings: Settings, keys_set: dict[str, bool], workdir: Path | None) -> list[Check]:
    checks: list[Check] = []
    required = required_keys(settings)
    for spec in KEYS:
        if keys_set.get(spec.name):
            checks.append(Check(id=f"key:{spec.name}", label=spec.label, level="ok", detail="définie"))
        elif spec.name in required:
            detail = f"absente — {spec.purpose}"
            checks.append(Check(id=f"key:{spec.name}", label=spec.label, level="error", detail=detail))
        elif spec.name == "ELEVENLABS_API_KEY":
            checks.append(Check(id=f"key:{spec.name}", label=spec.label, level="warning", detail="absente"))

    ffmpeg, ffprobe = find_tool("ffmpeg"), find_tool("ffprobe")
    for name, path in {"ffmpeg": ffmpeg, "ffprobe": ffprobe}.items():
        detail = str(path) if path else "introuvable"
        checks.append(Check(id=name, label=name, level="ok" if path else "error", detail=detail))
    if ffmpeg is not None:
        try:
            filters = subprocess.run(
                [str(ffmpeg), "-hide_banner", "-filters"], capture_output=True, text=True, timeout=20
            ).stdout
            ok = has_libass(filters)
        except (OSError, subprocess.SubprocessError):
            ok = False
        detail = "disponible" if ok else "absente : les sous-titres ne seront pas incrustés"
        checks.append(Check(id="libass", label="libass (sous-titres)", level="ok" if ok else "error", detail=detail))

    if workdir is None:
        checks.append(Check(id="workdir", label="Dossier de travail", level="error", detail="non choisi"))
    else:
        ok = _writable(workdir)
        detail = str(workdir) + ("" if ok else " — pas accessible en écriture")
        checks.append(Check(id="workdir", label="Dossier de travail", level="ok" if ok else "error", detail=detail))
    return checks
