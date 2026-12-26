"""Adding, removing and moving scenes of a script (#300).

Scenes are only known by their position, so this is allowed while nothing is attached to a position yet: no
scene image, 2D drawing, clip, scene sound, per-scene choice or validation, and no final video. What is
already made from the script (voice, fact-check) may exist: it becomes stale, and the fact-check verdicts
follow their scene to its new position so that only the changed scenes are checked again.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from ...core import run_state as rs
from ...core.ambience_index import Index as AmbienceIndex
from ...core.assembly_options import AssemblyOptions
from ...core.diagram_plan import plan_path
from ...core.run_state import RunState
from ...core.script_plan import PLAN_LABELS
from ...core.script_rules import BEATS
from ..factcheck.fact_checker import FactCheckReport

REFUSED = "Des images existent déjà : l'ajout ou la suppression de scènes n'est plus possible."

Direction = Literal["up", "down"]
#: Old position of each scene that is kept → its new position.
Mapping = dict[int, int]


#: Without the manifest nothing says what was validated: nothing is moved.
UNREADABLE = "manifest.json absent ou illisible : les scènes ne peuvent pas être modifiées."


def scene_edit_allowed(run_dir: Path) -> tuple[bool, str]:
    """Whether scenes may still be added, removed or moved, and why not (French)."""
    visuals = run_dir / rs.VISUALS_DIR
    clips = run_dir / rs.CLIPS_DIR
    try:
        state = RunState.load(run_dir)
    except (OSError, ValueError):
        return False, UNREADABLE
    options = AssemblyOptions.load(run_dir)
    made = (
        any(visuals.glob("scene_*"))
        or any(path.is_file() for path in (visuals / "layers").rglob("*"))
        or any(clips.glob("scene_*"))
        or bool(_clip_index(clips / "index.json"))
        or any((run_dir / "segments").glob("*.mp4"))
        or bool(options.flash_scenes or options.camera_moves or options.depth_choices or options.transition_scenes)
        or bool(AmbienceIndex.load(run_dir).scenes)
        or bool(state.scene_validations)
        or plan_path(run_dir).exists()
        or (run_dir / rs.FINAL).exists()
    )
    return (False, REFUSED) if made else (True, "")


def _clip_index(path: Path) -> bool:
    """True when the clip index names a scene (a paid task, a choice of model, a ticked scene)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return any(data.get(key) for key in ("scenes", "selected", "scene_models", "scene_durations"))


class Position(BaseModel):
    """What may be done with one scene; ``delete`` is None when it may be removed, else the reason."""

    delete: str | None = None
    up: bool = False
    down: bool = False


class SceneStructure(BaseModel):
    """What the app may offer (the front computes nothing)."""

    allowed: bool
    reason: str = ""
    scenes: list[Position] = Field(default_factory=list)
    #: ``beats[i]``: the beats a scene inserted at position ``i + 1`` may have.
    beats: list[list[str]] = Field(default_factory=list)


def _beats(scenes: list[Any]) -> list[str]:
    return [str(scene.get("beat", "")) if isinstance(scene, dict) else "" for scene in scenes]


def _rank(beat: str, default: int) -> int:
    return BEATS.index(beat) if beat in BEATS else default


def insert_beats(scenes: list[Any], index: int) -> list[str]:
    """The beats that keep the order of the story for a scene inserted at ``index``."""
    beats = _beats(scenes)
    low = _rank(beats[index - 1], 0)
    high = _rank(beats[index], len(BEATS) - 1) if index < len(beats) else len(BEATS) - 1
    return list(BEATS[low : high + 1])


def delete_refusal(scenes: list[Any], index: int, minimum: int) -> str | None:
    beats = _beats(scenes)
    if index == 0:
        return "La première scène est l'accroche : elle ne se supprime pas."
    if len(scenes) <= minimum:
        return f"Il faut {minimum} scènes au moins."
    if beats.count(beats[index]) == 1:
        return "C'est la seule scène de cette partie du récit."
    return None


def can_move(scenes: list[Any], index: int, direction: Direction) -> bool:
    """A scene only changes places with a neighbour of the same beat, and never with the first one."""
    other = index - 1 if direction == "up" else index + 1
    beats = _beats(scenes)
    return index > 0 and 0 < other < len(scenes) and beats[index] == beats[other]


def structure(run_dir: Path, raw: dict[str, Any], minimum: int) -> SceneStructure:
    allowed, reason = scene_edit_allowed(run_dir)
    scenes = raw.get("scenes") or []
    if not allowed or not scenes:
        return SceneStructure(allowed=allowed and bool(scenes), reason=reason)
    return SceneStructure(
        allowed=True,
        scenes=[
            Position(
                delete=delete_refusal(scenes, i, minimum),
                up=can_move(scenes, i, "up"),
                down=can_move(scenes, i, "down"),
            )
            for i in range(len(scenes))
        ],
        beats=[insert_beats(scenes, i) for i in range(1, len(scenes) + 1)],
    )


def empty_scene(beat: str) -> dict[str, Any]:
    shot = {"frame": "", "motion": "", "characters": [], "camera": "static", "light": ""}
    return {"text": "", "beat": beat, "shot": shot, "claims": []}


def insert_scene(raw: dict[str, Any], index: int, beat: str) -> tuple[dict[str, Any], Mapping]:
    """A copy of ``raw`` with an empty scene at ``index``.

    Raises:
        ValueError: with a French message.
    """
    script: dict[str, Any] = json.loads(json.dumps(raw))
    scenes = script.get("scenes") or []
    if not 1 <= index <= len(scenes):
        raise ValueError("Une scène s'ajoute après la première.")
    if beat not in insert_beats(scenes, index):
        raise ValueError("Cette partie du récit casserait l'ordre à cet endroit.")
    mapping = {old: old if old < index else old + 1 for old in range(len(scenes))}
    scenes.insert(index, empty_scene(beat))
    _renumber(script, mapping)
    return script, mapping


def delete_scene(raw: dict[str, Any], index: int, minimum: int) -> tuple[dict[str, Any], Mapping, list[str]]:
    """A copy of ``raw`` without scene ``index``, and a warning per essential no scene says anymore.

    Raises:
        ValueError: with a French message.
    """
    script: dict[str, Any] = json.loads(json.dumps(raw))
    scenes = script.get("scenes") or []
    if not 0 <= index < len(scenes):
        raise ValueError(f"Scène {index + 1} inconnue")
    refusal = delete_refusal(scenes, index, minimum)
    if refusal:
        raise ValueError(refusal)
    mapping = {old: old if old < index else old - 1 for old in range(len(scenes)) if old != index}
    del scenes[index]
    return script, mapping, _renumber(script, mapping)


def move_scene(raw: dict[str, Any], index: int, direction: Direction) -> tuple[dict[str, Any], Mapping]:
    script: dict[str, Any] = json.loads(json.dumps(raw))
    scenes = script.get("scenes") or []
    if not (0 <= index < len(scenes) and can_move(scenes, index, direction)):
        raise ValueError("Une scène ne se déplace qu'à l'intérieur de sa partie du récit.")
    other = index - 1 if direction == "up" else index + 1
    scenes[index], scenes[other] = scenes[other], scenes[index]
    mapping = {i: i for i in range(len(scenes))} | {index: other, other: index}
    _renumber(script, mapping)
    return script, mapping


def _renumber(script: dict[str, Any], mapping: Mapping) -> list[str]:
    """Renumbers the scenes of ``essentials`` and ``plan``; returns a warning for each idea that lost its last one."""
    warnings = []
    plan = script.get("plan") or {}
    for name, label in PLAN_LABELS.items():
        idea = plan.get(name)
        if isinstance(idea, dict) and idea.get("scenes"):
            idea["scenes"] = sorted(mapping[i] for i in idea["scenes"] if i in mapping)
            if not idea["scenes"]:
                warnings.append(f"Plus aucune scène ne porte « {label} » : {idea.get('sentence', '')}")
    for essential in script.get("essentials") or []:
        if not isinstance(essential, dict) or not essential.get("scenes"):
            continue
        essential["scenes"] = sorted(mapping[i] for i in essential["scenes"] if i in mapping)
        if not essential["scenes"]:
            what = essential.get("fact") or "une information indispensable"
            warnings.append(f"Plus aucune scène ne dit : {what}")
    return warnings


def move_factcheck(run_dir: Path, mapping: Mapping) -> None:
    """The verdicts follow their scene; a removed scene loses its own."""
    try:
        report = FactCheckReport.load(run_dir / rs.FACTCHECK)
    except (OSError, ValueError):
        return
    report.checks = sorted(
        (check.model_copy(update={"scene": mapping[check.scene]}) for check in report.checks if check.scene in mapping),
        key=lambda check: check.scene,
    )
    report.scene_hashes = {mapping[i]: value for i, value in report.scene_hashes.items() if i in mapping}
    report.save(run_dir / rs.FACTCHECK)
    (run_dir / rs.FACTCHECK_REPORT).write_text(report.to_markdown(), encoding="utf-8")
