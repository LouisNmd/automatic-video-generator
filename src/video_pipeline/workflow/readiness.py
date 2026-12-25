"""What an assembly of the existing files would show (#481): the scenes without a picture, and what to warn about.

The assembly launched from the app pays for nothing: a scene is shown with what it has. Only a scene without any
picture stops it.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel

from ..core import run_state as rs
from ..core.config import Settings
from ..core.files import read_json
from ..engines.clips.generator import ClipGenerator
from .scene_validation import RunFacts, read_facts


class Readiness(BaseModel):
    """The scenes (0-based) concerned by each situation."""

    #: No image and no clip: the video cannot be made.
    missing_images: list[int] = []
    #: The image no longer matches the text, the plan or a character: shown as it is.
    outdated_images: list[int] = []
    #: « Clip IA » chosen, no clip made: shown as its image.
    missing_clips: list[int] = []
    #: A clip is still being made at the provider.
    pending_clips: list[int] = []


def readiness(run_dir: Path, settings: Settings) -> Readiness:
    """Read the run, without any network call. Empty without a readable script."""
    settings = settings.state_view()
    try:
        facts = read_facts(run_dir, settings)
        return _readiness(run_dir, facts)
    except (OSError, ValueError):
        return Readiness()


def _readiness(run_dir: Path, facts: RunFacts) -> Readiness:
    clips_dir = run_dir / rs.CLIPS_DIR
    index = ClipGenerator.load_index(clips_dir) if clips_dir.is_dir() else None
    # ``selected: None`` (every scene, for the CLI) is not a choice the person made: nothing to warn about.
    chosen = set(index.selected) if index is not None and index.selected is not None else set()
    pending = (
        {int(k) for k, e in index.scenes.items() if k.isdigit() and e.status == "pending"}
        if index is not None
        else set()
    )
    drawn = _layer_scenes(run_dir)
    found = Readiness()
    for i in range(facts.count):
        image = facts.images.get(i) is not None or (i in facts.two_d and i in drawn)
        if not image and facts.clip_files.get(i) is None:
            found.missing_images.append(i)
            continue
        if image and i in facts.image_redo:
            found.outdated_images.append(i)
        if not facts.clips_enabled:
            continue
        if i in pending and (i in chosen or index is None or index.selected is None):
            found.pending_clips.append(i)
        elif i in chosen and facts.clip_files.get(i) is None:
            found.missing_clips.append(i)
    return found


def _layer_scenes(run_dir: Path) -> set[int]:
    """Scenes with layer drawings, read from the index alone (the server never loads OpenCV)."""
    raw = read_json(run_dir / rs.VISUALS_DIR / "layers" / "index.json")
    scenes = raw.get("scenes") if isinstance(raw, dict) else None
    return {int(k) for k in scenes if str(k).isdigit()} if isinstance(scenes, dict) else set()


def scene_names(scenes: list[int]) -> str:
    """« la scène 4 », « les scènes 4 et 9 » (1-based, as on screen)."""
    names = [str(i + 1) for i in scenes]
    if len(names) == 1:
        return f"la scène {names[0]}"
    return f"les scènes {', '.join(names[:-1])} et {names[-1]}"
