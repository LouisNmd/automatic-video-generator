"""What the human check needs, as data: the validation checklist and the cost of the clips.

The CLI prints these (``Pipeline._print_validation_checklist``); the app shows
them. Both read the same functions, so they never disagree.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path

from pydantic import BaseModel

from ..core import run_state as rs
from ..core.clip_models import ClipModel, get_model
from ..core.config import Settings
from ..core.timeline import Timeline
from ..engines.montage.key_words import key_words


class ClipsEstimate(BaseModel):
    """Clips that ``assemble`` / ``animate`` would ask for: number, seconds and price (USD)."""

    scenes: int
    seconds: int
    dollars: float
    model: str
    provider: str
    price_per_second: float


class ChecklistItem(BaseModel):
    """One thing to check before animating and assembling."""

    id: str
    #: What to check, in French (the CLI prints it after the item number).
    label: str
    #: File of the run concerned (relative to the run folder), if any.
    file: str | None = None
    #: Second line, when there is one.
    detail: str | None = None


def load_timeline(run_dir: Path) -> Timeline | None:
    path = run_dir / rs.TIMELINE
    try:
        return Timeline.load(path) if path.exists() else None
    except ValueError:
        return None


def clips_estimate(
    run_dir: Path,
    settings: Settings,
    scenes: Iterable[int] | None = None,
    timeline: Timeline | None = None,
    model: ClipModel | None = None,
) -> ClipsEstimate | None:
    """Seconds and dollars of the clips of ``scenes``, from the real scene durations.

    By default the scenes are the selection of the run (every scene when there is none): that is what
    ``animate`` would pay for.

    Returns None when the run has no voice yet (no ``timeline.json``): the
    length of a clip depends on how long its scene is spoken.
    """
    # Late: it loads the HTTP client of the clip providers.
    from ..engines.clips.generator import ClipGenerator, clip_length

    clip_model = model or get_model(settings)
    timeline = timeline or load_timeline(run_dir)
    if timeline is None:
        return None
    if scenes is None:
        scenes = ClipGenerator.selection(run_dir / rs.CLIPS_DIR)
    wanted = None if scenes is None else set(scenes)
    chosen = [s for s in timeline.scenes if wanted is None or s.index in wanted]
    seconds = sum(clip_length(scene.spoken_duration, settings, clip_model) for scene in chosen)
    price = clip_model.price_per_second
    return ClipsEstimate(
        scenes=len(chosen),
        seconds=seconds,
        dollars=round(seconds * price, 2),
        model=clip_model.id,
        provider=clip_model.provider,
        price_per_second=price,
    )


def validation_checklist(run_dir: Path, settings: Settings) -> list[ChecklistItem]:
    """The checks to make before the paid clips and the assembly (same list in the CLI and the app)."""
    low, high = settings.project.target_duration_seconds
    items = [
        ChecklistItem(
            id="script", label="script.json → exactitude des faits + hook (voir factcheck.md)", file=rs.SCRIPT
        ),
        ChecklistItem(id="voice", label="voice.mp3 → naturel et prononciation", file=rs.VOICE),
        ChecklistItem(
            id="visuals",
            label=f"{rs.VISUALS_DIR}/ → chaque image montre-t-elle ce que dit la voix ?",
            file=rs.VISUALS_DIR,
            detail="Les personnages restent-ils les mêmes d'un plan à l'autre ?",
        ),
        ChecklistItem(id="captions", label="captions.ass → lisibilité et synchronisation", file=rs.CAPTIONS),
        ChecklistItem(id="duration", label=f"Durée totale cible : {low}-{high} secondes"),
    ]
    items += _emphasis_items(run_dir)
    return items


def _emphasis_items(run_dir: Path) -> list[ChecklistItem]:
    """One item per scene whose key word cannot be found in what the voice says (no effect is made for it)."""
    timeline = load_timeline(run_dir)
    if timeline is None:
        return []
    try:
        scenes = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8")).get("scenes", [])
    except (OSError, ValueError, AttributeError):
        return []
    _found, warnings = key_words([scene for scene in scenes if isinstance(scene, dict)], timeline)
    return [ChecklistItem(id=f"emphasis-{n}", label=warning, file=rs.SCRIPT) for n, warning in enumerate(warnings)]
