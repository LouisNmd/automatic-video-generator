"""The two paid calls of the « schéma animé » (#515): where things are in the drawings, then the sheet of each scene."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..core import costs, events
from ..core import run_state as rs
from ..core.config import Settings, missing_setting
from ..core.diagram_plan import DiagramPlan, Sightings, load_plan, load_sightings, save_plan, save_sightings
from ..core.run_files import read_script
from ..core.timeline import Timeline
from ..engines.diagram import planner, sighting
from .estimates import Estimate, estimate_diagram


@dataclass(frozen=True)
class Work:
    """What has to be asked for one video."""

    script: dict[str, Any]
    timeline: Timeline
    plan: DiagramPlan
    sightings: Sightings
    pictures: sighting.Wanted
    sheets: list[int]


def work(run_dir: Path, scenes: Collection[int] | None = None) -> Work:
    """What a run still needs; ``scenes`` are asked again even if nothing changed.

    Raises:
        ValueError: with a French message without a voice or a drawing, or for an unknown scene.
    """
    try:
        timeline = Timeline.load(run_dir / rs.TIMELINE)
    except (OSError, ValueError) as e:
        raise ValueError("Pas encore de voix (timeline.json) : faites d'abord la voix.") from e
    script = read_script(run_dir)
    written = script.get("scenes") or []
    if len(written) != len(timeline.scenes):
        raise ValueError("La voix ne correspond plus au script (nombre de scènes) : refaites la voix.")
    forced = set(scenes or [])
    if unknown := sorted(i for i in forced if not 0 <= i < len(written)):
        raise ValueError(f"Scène {unknown[0] + 1} inconnue (la vidéo en a {len(written)}).")
    drawings = sighting.drawings_of(run_dir, len(written))
    plan, sightings = load_plan(run_dir), load_sightings(run_dir)
    ids = [str(c.get("id")) for c in script.get("cast") or []]
    pictures = sighting.wanted(run_dir, drawings, ids, sightings, forced)
    return Work(script, timeline, plan, sightings, pictures, planner.wanted(plan, written, forced))


def estimate(settings: Settings, todo: Work) -> Estimate:
    return estimate_diagram(settings, len(todo.sheets), todo.pictures.count)


def prepare(settings: Settings, run_dir: Path, scenes: Collection[int] | None = None) -> dict[str, Any]:
    """Make the calls that are needed and write the two files; the first is kept if the second fails."""
    settings = rs.settings_of_run(run_dir, settings)
    todo = work(run_dir, scenes)
    if (todo.pictures.count or todo.sheets) and not settings.anthropic_api_key:
        raise ValueError(missing_setting("ANTHROPIC_API_KEY"))
    events.step("diagram", "started")
    try:
        with costs.context(run_dir, "diagram"):
            texts = [str(s.get("text", "")) for s in todo.script.get("scenes") or []]
            names = {str(c.get("id")): str(c.get("name") or "") for c in todo.script.get("cast") or []}
            sightings = sighting.sight(settings, todo.pictures, texts, names, todo.plan, todo.sightings)
            if todo.pictures.count:
                save_sightings(run_dir, sightings)
            plan = planner.write_plan(settings, todo.script, todo.timeline, sightings, todo.plan, todo.sheets)
            if todo.sheets:
                save_plan(run_dir, plan)
    except Exception as e:
        events.step("diagram", "failed", error=str(e))
        raise
    detail = f"{todo.pictures.count} image(s) repérée(s), {len(todo.sheets)} fiche(s)"
    events.step("diagram", "done", detail=detail)
    return {"images": todo.pictures.count, "sheets": len(todo.sheets)}
