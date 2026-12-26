"""The diagram of a run as the person sees and corrects it (#516). Free: nothing here calls a paid service.

A sheet or a box written here is ``by: hand``: no later preparation replaces it. A sheet with a problem is saved
all the same: the scene is shown as a plain picture until it is fixed.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..core import run_state as rs
from ..core.config import Settings
from ..core.diagram_check import sheet_problems, usable
from ..core.diagram_plan import (
    DiagramPlan,
    SceneEntry,
    SceneSighting,
    Sheet,
    Sightings,
    Thing,
    cleaned,
    load_plan,
    load_sightings,
    plan_path,
    read_on,
    save_plan,
    save_sightings,
    sightings_path,
)
from ..core.hashing import sha256_file
from ..core.run_files import read_script, scene_image
from ..core.run_lock import run_lock
from ..core.timeline import Timeline
from . import diagram


@dataclass(frozen=True)
class _Run:
    scenes: list[dict[str, Any]]
    cast: list[dict[str, Any]]
    timeline: Timeline | None
    plan: DiagramPlan
    sightings: Sightings


def _read(run_dir: Path) -> _Run:
    script = read_script(run_dir)
    try:
        timeline: Timeline | None = Timeline.load(run_dir / rs.TIMELINE)
    except (OSError, ValueError):
        timeline = None
    scenes = [s if isinstance(s, dict) else {} for s in script.get("scenes") or []]
    cast = [c for c in script.get("cast") or [] if isinstance(c, dict)]
    return _Run(scenes, cast, timeline, load_plan(run_dir), load_sightings(run_dir))


def read_cast(run_dir: Path) -> list[tuple[str, str]]:
    """Id and name of each character of the story."""
    return [(str(c.get("id")), str(c.get("name") or c.get("id"))) for c in _read(run_dir).cast]


def _digest(run_dir: Path, index: int) -> str:
    path = scene_image(run_dir / rs.VISUALS_DIR, index)
    return sha256_file(path) if path else ""


def _problems(run: _Run, index: int) -> list[str]:
    if run.timeline is None or str(index) not in run.plan.scenes:
        return []
    ids = [str(c.get("id")) for c in run.cast]
    return sheet_problems(run.plan, index, run.scenes, run.timeline, run.sightings, ids)


def reasons(run_dir: Path) -> dict[int, str]:
    """By scene, why it would be assembled as a plain picture (French); empty without a voice."""
    run = _read(run_dir)
    if run.timeline is None:
        return {}
    ids = [str(c.get("id")) for c in run.cast]
    seen = {key: read_on(s, _digest(run_dir, int(key))) for key, s in run.sightings.scenes.items() if key.isdigit()}
    current = run.sightings.model_copy(update={"scenes": seen})
    return usable(run.plan, run.scenes, run.timeline, current, ids)[1]


@dataclass(frozen=True)
class State:
    """Where the preparation stands, for the bottom bar."""

    #: ``blocked`` (no voice or an image missing), ``never``, ``outdated`` or ``ready``.
    state: str
    #: Scenes (0-based) that a preparation would ask Claude about.
    outdated: list[int]
    usd_low: float = 0.0
    usd_high: float = 0.0
    #: What is missing, when blocked (French).
    why: str = ""


def state(run_dir: Path, settings: Settings) -> State:
    try:
        todo = diagram.work(run_dir)
    except ValueError as e:
        return State("blocked", [], why=str(e))
    estimate = diagram.estimate(settings, todo)
    outdated = sorted({*todo.sheets, *todo.pictures.scenes})
    never = not plan_path(run_dir).is_file() and not sightings_path(run_dir).is_file()
    name = "never" if never else "outdated" if todo.sheets or todo.pictures.count else "ready"
    return State(name, outdated, estimate.usd_low, estimate.usd_high)


@dataclass(frozen=True)
class SceneState:
    index: int
    sentence: str
    words: list[str]
    entry: SceneEntry | None
    problems: list[str]
    #: Why the sheet or the boxes are to be done again (French).
    outdated: list[str]
    objects: list[Thing]
    #: Boxes placed by hand on an earlier drawing, to confirm.
    previous: list[Thing]
    heads: list[tuple[int, int, int, int]]


def scene_states(run_dir: Path) -> list[SceneState]:
    run = _read(run_dir)
    found = []
    for i, scene in enumerate(run.scenes):
        entry = run.plan.scenes.get(str(i))
        seen = run.sightings.scenes.get(str(i)) or SceneSighting()
        sentence = str(scene.get("text", ""))
        stale = bool(seen.drawing) and seen.drawing != _digest(run_dir, i)
        outdated = []
        if entry and entry.text and entry.text != sentence:
            hand = " : enregistrez-la à nouveau" if entry.by == "hand" else ""
            outdated.append(f"La phrase a changé depuis la fiche{hand}.")
        if stale:
            outdated.append("L'image a changé : les cadres des objets sont à mettre à jour.")
        previous = [*(o for o in seen.objects if stale and o.by == "hand"), *seen.previous]
        words = []
        if run.timeline and i < len(run.timeline.scenes):
            words = [w.text for w in run.timeline.scenes[i].words]
        found.append(
            SceneState(
                index=i,
                sentence=sentence,
                words=words or sentence.split(),
                entry=entry,
                problems=_problems(run, i),
                outdated=outdated,
                objects=[] if stale else seen.objects,
                previous=previous,
                heads=[] if stale else seen.heads,
            )
        )
    return found


def _scene_of(run: _Run, index: int) -> str:
    if not 0 <= index < len(run.scenes):
        raise ValueError(f"Scène {index + 1} inconnue (la vidéo en a {len(run.scenes)}).")
    return str(run.scenes[index].get("text", ""))


def save_sheet(run_dir: Path, index: int, sheet: Sheet) -> None:
    """Write the person's sheet; Claude's one is kept aside."""
    with run_lock(run_dir, "diagram"):
        run = _read(run_dir)
        sentence = _scene_of(run, index)
        old = run.plan.scenes.get(str(index))
        if sheet.figure == "belief" and not sheet.belief:  # the person never sees the identifier
            sheet = sheet.model_copy(update={"belief": f"idee_{index}"})
        entry = SceneEntry(sheet=cleaned(sheet), by="hand", text=sentence)
        if old and old.by == "claude":
            entry.proposed, entry.proposed_text = old.sheet, old.text
        elif old:
            entry.proposed, entry.proposed_text = old.proposed, old.proposed_text
        run.plan.scenes[str(index)] = entry
        save_plan(run_dir, run.plan)


def restore(run_dir: Path, index: int) -> None:
    """Put Claude's sheet back.

    Raises:
        ValueError: when there is no proposal for the scene.
    """
    with run_lock(run_dir, "diagram"):
        run = _read(run_dir)
        _scene_of(run, index)
        entry = run.plan.scenes.get(str(index))
        if entry is None or entry.proposed is None:
            raise ValueError("Aucune proposition de Claude à reprendre pour cette scène.")
        run.plan.scenes[str(index)] = SceneEntry(sheet=entry.proposed, text=entry.proposed_text)
        save_plan(run_dir, run.plan)


def save_objects(run_dir: Path, index: int, objects: list[Thing], previous: list[Thing]) -> None:
    """The objects of a scene and the boxes still to confirm. A box that did not move keeps who placed it.

    Raises:
        ValueError: for a box upside down, an empty or repeated name, or a scene without a drawing.
    """
    with run_lock(run_dir, "diagram"):
        run = _read(run_dir)
        _scene_of(run, index)
        digest = _digest(run_dir, index)
        if not digest:
            raise ValueError(f"La scène {index + 1} n'a pas d'image.")
        seen = run.sightings.scenes.get(str(index)) or SceneSighting(unread=True)
        read = {o.name: o for o in seen.objects} if seen.drawing == digest else {}
        kept: dict[str, Thing] = {}
        for thing in objects:
            name = " ".join(thing.name.lower().split())
            x0, y0, x1, y1 = thing.box
            if not name or name in kept:
                raise ValueError("Chaque objet a un nom, différent des autres.")
            if x1 <= x0 or y1 <= y0:
                raise ValueError(
                    f"Le cadre de « {name} » est vide : cliquez le coin haut gauche puis le coin bas droit."
                )
            same = name in read and read[name].box == thing.box
            kept[name] = Thing(name=name, box=thing.box, by=read[name].by if same else "hand")
        run.sightings.scenes[str(index)] = SceneSighting(
            drawing=digest,
            objects=list(kept.values()),
            heads=seen.heads if seen.drawing == digest else [],
            previous=previous,
            # Heads read on this drawing stay; another drawing is still to be read.
            unread=seen.unread or seen.drawing not in ("", digest),
        )
        save_sightings(run_dir, run.sightings)
