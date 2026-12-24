"""The person's gestures on one scene: validate or reopen a part, validate the whole scene."""

from __future__ import annotations

import contextlib
import copy
from pathlib import Path

from ..core.config import Settings
from ..core.run_state import RunState, Validation
from .scene_validation import LABELS, PARTS, UPSTREAM, ScenePartState, part_fingerprints, read_facts, scene_states
from .validation import validate_stage


def validate_part(run_dir: Path, settings: Settings, index: int, part: str) -> list[dict[str, ScenePartState]]:
    """Validate one part of one scene (free).

    Raises:
        ValueError: with a French message when the scene or the part is unknown, the part is not made yet, or
            an upstream part is not validated.
    """
    if part not in PARTS:
        raise ValueError(f"Partie inconnue : {part} (image, animation ou montage).")
    states = scene_states(run_dir, settings)
    if not 0 <= index < len(states):
        raise ValueError(f"Scène inconnue : {index + 1} (la vidéo en a {len(states)}).")
    mine = states[index]
    for up in UPSTREAM[part]:
        if mine[up].status not in ("validated", "skipped"):
            raise ValueError(f"Validez d'abord « {LABELS[up]} » de la scène {index + 1}.")
    view = mine[part]
    if view.status == "skipped":
        raise ValueError(f"La scène {index + 1} n'est pas animée : il n'y a rien à valider.")
    needed = {"image": ("cast", "Personnages"), "animation": ("voice", "Voix")}.get(part)
    if needed and needed[0] not in RunState.load(run_dir).validations:
        raise ValueError(f"Validez d'abord « {needed[1]} » : la scène {index + 1} en dépend.")
    if view.status in ("ready", "locked"):
        raise ValueError(f"« {LABELS[part]} » de la scène {index + 1} n'est pas encore fait(e) : lancez-le d'abord.")
    if view.status == "running":
        raise ValueError(f"« {LABELS[part]} » de la scène {index + 1} est en cours : attendez la fin de la tâche.")
    facts = read_facts(run_dir, settings)
    fps = part_fingerprints(facts, settings, index)
    run = RunState.load(run_dir)
    run.scene_validations.setdefault(str(index), {})[part] = Validation(
        fingerprint=fps[part] or "", inputs={up: fps[up] or "" for up in UPSTREAM[part]}
    )
    run.save(run_dir)
    states = scene_states(run_dir, settings)
    _validate_global_stage(run_dir, settings, states, part)
    return states


def scene_done(views: dict[str, ScenePartState]) -> bool:
    """True when every part of a scene that applies is validated."""
    return all(view.status in ("validated", "skipped") for view in views.values())


def next_scene_to_validate(states: list[dict[str, ScenePartState]], index: int) -> int | None:
    """The scene to open once ``index`` is validated: the first not done after it, else the first left, else None."""
    pending = [i for i, views in enumerate(states) if i != index and not scene_done(views)]
    return next((i for i in pending if i > index), pending[0] if pending else None)


def validate_scene(run_dir: Path, settings: Settings, index: int) -> tuple[list[dict[str, ScenePartState]], int | None]:
    """Validate every part of one scene in one gesture (free): image, animation (unless skipped), montage.

    All or nothing: when a part is not made yet (missing image, a clip chosen but absent), nothing is written.
    A part already validated is left as it is, so a second call changes nothing.

    Returns:
        The states of every scene and the next scene to validate (see ``next_scene_to_validate``).

    Raises:
        ValueError: with a French message when the scene is unknown or a part cannot be validated.
    """
    states = scene_states(run_dir, settings)
    if not 0 <= index < len(states):
        raise ValueError(f"Scène inconnue : {index + 1} (la vidéo en a {len(states)}).")
    number = index + 1
    facts = read_facts(run_dir, settings)
    fps = part_fingerprints(facts, settings, index)
    mine = states[index]
    if mine["image"].status == "running" or mine["animation"].status == "running":
        raise ValueError(f"Une tâche travaille sur la scène {number} : attendez sa fin.")
    if fps["image"] is None:
        raise ValueError(f"L'image de la scène {number} n'est pas encore faite : dessinez-la d'abord.")
    if mine["animation"].status != "skipped" and fps["animation"] is None:
        raise ValueError(
            f"Un clip est choisi pour la scène {number} mais il n'existe pas : lancez-le, "
            "ou retirez la scène de la liste des scènes à animer."
        )
    if fps["montage"] is None:
        raise ValueError(f"Le montage de la scène {number} n'est pas encore prêt.")
    run = RunState.load(run_dir)
    before_scenes = copy.deepcopy(run.scene_validations)
    before_stages = copy.deepcopy(run.validations)
    try:
        for part in PARTS:
            current = scene_states(run_dir, settings)[index][part]
            if current.status in ("validated", "skipped"):
                continue
            validate_part(run_dir, settings, index, part)
    except ValueError:
        # Nothing stays half done: the scene and the global stages go back to what they were.
        run = RunState.load(run_dir)
        run.scene_validations = before_scenes
        run.validations = before_stages
        run.save(run_dir)
        raise
    states = scene_states(run_dir, settings)
    return states, next_scene_to_validate(states, index)


#: The global stage each part completes.
GLOBAL_STAGE = {"image": "keyframes", "animation": "clips", "montage": "assemble"}


def _validate_global_stage(
    run_dir: Path, settings: Settings, states: list[dict[str, ScenePartState]], part: str
) -> None:
    """The last scene validated validates the global stage, by the same path as the stage's own button."""

    concerned = [views[part].status for views in states if views[part].status != "skipped"]
    if not concerned or any(status != "validated" for status in concerned):
        return
    # An earlier stage not validated, or the stage not made: the scenes stay validated, nothing more.
    with contextlib.suppress(ValueError):
        validate_stage(run_dir, settings, GLOBAL_STAGE[part])


def reopen_part(run_dir: Path, settings: Settings, index: int, part: str) -> list[dict[str, ScenePartState]]:
    """Forget the validation of one part (free). Nothing else changes: files and the other parts stay as they are."""
    if part not in PARTS:
        raise ValueError(f"Partie inconnue : {part} (image, animation ou montage).")
    run = RunState.load(run_dir)
    count = len(scene_states(run_dir, settings))
    if not 0 <= index < count:
        raise ValueError(f"Scène inconnue : {index + 1} (la vidéo en a {count}).")
    changed = run.scene_validations.get(str(index), {}).pop(part, None) is not None
    # Reopening takes the forced mark away: the global stage follows its scenes again (#352).
    stage = run.validations.get(GLOBAL_STAGE[part])
    if stage is not None and stage.forced:
        stage.forced, changed = False, True
    if part == "montage" and run.forced_unlock is not None:
        run.forced_unlock, changed = None, True
    if changed:
        run.save(run_dir)
    return scene_states(run_dir, settings)
