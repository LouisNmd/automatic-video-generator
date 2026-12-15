"""``video-gen check``: which configuration is read, and which keys are set."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from dotenv import dotenv_values

from . import config
from .tools import FFMPEG_HELP, find_tool, missing_tools

__all__ = ["FFMPEG_HELP", "KEYS", "ffmpeg_report", "missing_tools", "report", "run"]

#: Variable → what it is for ("" = optional).
KEYS = {
    "ANTHROPIC_API_KEY": "obligatoire (scripts, vérification des faits)",
    "ELEVENLABS_API_KEY": "voix ElevenLabs (sinon edge-tts)",
    "ELEVENLABS_VOICE_ID": "voix ElevenLabs (défaut : Adam)",
    "USE_ELEVENLABS": "",
    "GEMINI_API_KEY": "obligatoire (personnages et images clés)",
    "WAVESPEED_API_KEY": "clips animés MAGI-2 (clips.provider: wavespeed)",
    "SAND_API_KEY": "clips animés MAGI-2 (clips.provider: sandai)",
    "OUTPUT_DIR": "",
    "TEMP_DIR": "",
    "LOG_LEVEL": "",
    "VIDEO_GEN_ROOT": "",
    "VIDEO_GEN_DATA": "",
    "FFMPEG_PATH": "",
    "FFPROBE_PATH": "",
}


def ffmpeg_report() -> list[str]:
    missing = missing_tools()
    if missing:
        return [f"FFmpeg        : INTROUVABLE ({', '.join(missing)}) — {FFMPEG_HELP}"]
    ffmpeg, ffprobe = find_tool("ffmpeg"), find_tool("ffprobe")
    filters = subprocess.run([str(ffmpeg), "-hide_banner", "-filters"], capture_output=True, text=True).stdout
    line = f"FFmpeg        : {ffmpeg}"
    line += "" if has_libass(filters) else " — ⚠ sans libass : les sous-titres ne seront pas incrustés"
    return [line, f"ffprobe       : {ffprobe}"]


def has_libass(filters_output: str) -> bool:
    """Whether ``ffmpeg -filters`` lists the ``ass`` filter (libass, needed for the captions)."""
    return any(line.split()[1:2] == ["ass"] for line in filters_output.splitlines() if line.strip())


def _mask(value: str) -> str:
    return value if len(value) <= 8 else f"{value[:4]}…{value[-4:]} ({len(value)} caractères)"


def report(root: Path, env_file: Path | None, cwd: Path | None = None) -> str:
    cwd = cwd or Path.cwd()
    settings_file = root / config.SETTINGS_FILE
    if not settings_file.exists():
        settings_file = config.resource_path(config.SETTINGS_FILE)
    lines = [
        *ffmpeg_report(),
        f"Données       : {root}",
        f"settings.yaml : {settings_file if settings_file.exists() else 'INTROUVABLE'}",
    ]
    if env_file is None:
        lines.append(f".env          : INTROUVABLE (cherché dans {root} et {cwd})")
    else:
        lines.append(f".env          : {env_file}")
    for folder in {root, cwd}:
        for lookalike in sorted(folder.iterdir()):
            # ".env.txt" (TextEdit), "env", ".env.rtf"…: look like a .env but are not read.
            if (
                lookalike.is_file()
                and lookalike.name not in (".env", ".env.example")
                and re.fullmatch(r"\.?env(\.[a-z]+)?\s*", lookalike.name, re.IGNORECASE)
            ):
                lines.append(
                    f"  ⚠ fichier {lookalike.name} trouvé dans {folder} : il n'est pas lu (renommez-le en .env)"
                )

    in_file = {k: v or "" for k, v in dotenv_values(env_file).items()} if env_file else {}
    lines.append("")
    for key, purpose in KEYS.items():
        value = os.environ.get(key, "").strip()
        secret = any(word in key for word in ("KEY", "SECRET", "TOKEN"))
        status = (_mask(value) if secret else value) if value else "absente"
        origin = ""
        if value and key in in_file and in_file[key].strip() != value:
            origin = " — ⚠ la valeur exportée dans le terminal remplace celle du .env"
        elif value and key not in in_file:
            origin = " — définie dans le terminal"
        if value or purpose:
            lines.append(f"  {key:<24} {status}{origin}{f'  [{purpose}]' if not value and purpose else ''}")
    unknown = sorted(set(in_file) - set(KEYS))
    for key in unknown:
        near = [k for k in KEYS if k.replace("_", "") == key.upper().replace("_", "").replace(" ", "")]
        hint = f" (vouliez-vous dire {near[0]} ?)" if near else ""
        lines.append(f"  ⚠ variable inconnue dans .env : {key!r}{hint}")
    return "\n".join(lines)


def run() -> str:
    """The report of ``video-gen check``, with the 2D engine's versions and a one-second diagnostic render (#177)."""
    from .motion2d.diagnostic import report_lines

    text = report(config.data_root(), config.ENV_FILE)
    return "\n".join([text, *report_lines(config.load_settings())])
