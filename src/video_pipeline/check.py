"""``video-gen check``: which configuration is read, and which keys are set."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

from dotenv import dotenv_values

from . import config

#: Variable → what it is for ("" = optional).
KEYS = {
    "ANTHROPIC_API_KEY": "obligatoire (scripts, vérification des faits, choix des images)",
    "ELEVENLABS_API_KEY": "voix ElevenLabs (sinon edge-tts)",
    "ELEVENLABS_VOICE_ID": "voix ElevenLabs (défaut : Adam)",
    "USE_ELEVENLABS": "",
    "EUROPEANA_API_KEY": "source d'images Europeana",
    "SMITHSONIAN_API_KEY": "source d'images Smithsonian",
    "GEMINI_API_KEY": "images IA de dernier recours",
    "TIKTOK_CLIENT_KEY": "publication TikTok",
    "TIKTOK_CLIENT_SECRET": "publication TikTok",
    "INSTAGRAM_USER_ID": "publication Instagram",
    "INSTAGRAM_ACCESS_TOKEN": "publication Instagram",
    "OUTPUT_DIR": "",
    "TEMP_DIR": "",
    "LOG_LEVEL": "",
    "VIDEO_GEN_ROOT": "",
}


FFMPEG_HELP = (
    "FFmpeg est introuvable (ffmpeg et ffprobe). Sur Mac : brew install ffmpeg "
    "(Homebrew : https://brew.sh), puis ouvrez un nouveau terminal."
)


def missing_tools() -> list[str]:
    return [tool for tool in ("ffmpeg", "ffprobe") if shutil.which(tool) is None]


def ffmpeg_report() -> list[str]:
    missing = missing_tools()
    if missing:
        return [f"FFmpeg        : INTROUVABLE ({', '.join(missing)}) — brew install ffmpeg"]
    filters = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True).stdout
    has_ass = any(line.split()[1:2] == ["ass"] for line in filters.splitlines() if line.strip())
    line = f"FFmpeg        : {shutil.which('ffmpeg')}"
    return [line + ("" if has_ass else " — ⚠ sans libass : les sous-titres ne seront pas incrustés")]


def _mask(value: str) -> str:
    return value if len(value) <= 8 else f"{value[:4]}…{value[-4:]} ({len(value)} caractères)"


def report(root: Path, env_file: Path | None, cwd: Path | None = None) -> str:
    cwd = cwd or Path.cwd()
    lines = [
        *ffmpeg_report(),
        f"Projet        : {root}",
        f"settings.yaml : {'trouvé' if (root / 'config' / 'settings.yaml').exists() else 'INTROUVABLE'}",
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
    return report(config.PROJECT_ROOT, config.ENV_FILE)
