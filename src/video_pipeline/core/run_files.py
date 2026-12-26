"""What the engines read of a run folder: the script and the key frames."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from . import run_state as rs
from .script_models import Script

CREDITS = "credits.txt"


IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")


def find_image(output_dir: Path, stem: str) -> Path | None:
    for suffix in IMAGE_SUFFIXES:
        candidate = output_dir / f"{stem}{suffix}"
        if candidate.exists():
            return candidate
    return None


def scene_image(output_dir: Path, index: int) -> Path | None:
    """Return the key frame of scene ``index`` whatever its extension."""
    return find_image(output_dir, f"scene_{index:02d}")


def cast_image(visuals: Path, member_id: str) -> Path | None:
    """The reference image of a character (``visuals/cast/<id>.*``), whatever its extension."""
    folder = visuals / "cast"
    matches = sorted(folder.glob(f"{member_id}.*")) if folder.is_dir() else []
    return matches[0] if matches else None


def load_script(script: dict[str, Any]) -> Script:
    """Validate ``script.json`` for the cartoon visuals.

    Raises:
        ValueError: with a French message when the script predates the cartoon format or was mis-edited.
    """
    try:
        return Script.model_validate(script)
    except ValidationError as e:
        fields = ", ".join(".".join(str(p) for p in err["loc"]) for err in e.errors()[:5])
        raise ValueError(
            f"script.json n'est pas au format dessin animé (champs en cause : {fields}). S'il date d'avant ce "
            "format, faites-en écrire un nouveau : video-gen regenerate RUN script"
        ) from e


def raw_scenes(run_dir: Path) -> list[dict[str, Any]]:
    """The scenes of ``script.json`` as written (tolerant: none when the file is missing or broken)."""
    try:
        scenes = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8")).get("scenes", [])
    except (OSError, ValueError, AttributeError):
        return []
    return [scene for scene in scenes if isinstance(scene, dict)]


def read_script(run_dir: Path) -> dict[str, Any]:
    try:
        data = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ValueError(f"script.json illisible : {e}") from e
    if not isinstance(data, dict):
        raise ValueError("script.json illisible")
    return data


def checked_script(run_dir: Path) -> dict[str, Any]:
    """``script.json``, refused with a French message when a step could not use it."""
    path = run_dir / rs.SCRIPT
    try:
        script = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise ValueError(f"{path} n'est pas un JSON valide : {e}") from e
    if not isinstance(script, dict) or not script.get("scenes"):
        raise ValueError(f"{path} ne contient aucune scène")
    for i, scene in enumerate(script["scenes"]):
        if not isinstance(scene, dict) or not str(scene.get("text", "")).strip():
            raise ValueError(f"{path} : la scène {i} n'a pas de texte")
    return script
