"""Accept, keep or take back the new plans proposed for the images of a run."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core import run_files
from ..core.config import Settings
from ..core.run_files import load_script
from ..core.run_lock import run_lock
from ..core.script_models import Script
from ..engines.images.image_texts import keep_french
from ..engines.images.shot_review import SceneReview, ShotReview, exclusions, plan_fingerprint
from . import editing
from .refused import Refused


def _read(run_dir: Path) -> tuple[dict[str, Any], Script]:
    raw = run_files.read_script(run_dir)
    return raw, load_script(raw)


def _write(
    run_dir: Path, settings: Settings, patches: list[editing.ScenePatch], before: dict[str, Any], clear: list[int]
) -> None:
    """One write, the same way as the editor. ``clear``: scenes that had no staging (going back)."""
    raw = editing.apply_patch(before, editing.ScriptPatch(scenes=patches))
    for index in clear:
        raw["scenes"][index].pop("staging", None)
    editing.save_edited(run_dir, settings, before, raw, plans_only=True)


def _patch_of(index: int, shot: dict[str, Any], staging: dict[str, Any] | None) -> editing.ScenePatch:
    fields = {k: v for k, v in shot.items() if k in editing.ShotPatch.model_fields}
    return editing.ScenePatch.model_validate({"index": index, "shot": fields, "staging": staging})


def accept(run_dir: Path, settings: Settings, scenes: list[int] | None) -> None:
    """Write the pending plans of ``scenes`` (None = all of them). Free: nothing is drawn.

    Raises:
        Refused: a scene changed since its proposal; nothing is written.
    """
    with run_lock(run_dir, "shots"):
        before, script = _read(run_dir)
        review = ShotReview.load(run_dir)
        excluded = exclusions(run_dir, script)
        chosen: list[SceneReview] = []
        for record in review.scenes:
            if record.status != "pending" or record.shot is None or record.index >= len(script.scenes):
                continue
            if scenes is not None and record.index not in scenes:
                continue
            if record.index in excluded or record.fingerprint != plan_fingerprint(script, record.index):
                continue
            chosen.append(record)
        if not chosen or (scenes is not None and len(chosen) < len(set(scenes))):
            raise Refused("La scène a changé depuis cette proposition : relisez les images. Rien n'est enregistré.")
        patches = [_patch_of(r.index, r.shot or {}, r.staging) for r in chosen]
        previous = {
            r.index: {
                "shot": script.scenes[r.index].shot.model_dump(mode="json", exclude_none=True),
                "staging": before["scenes"][r.index].get("staging"),
            }
            for r in chosen
        }
        _write(run_dir, settings, patches, before, [])
        _, after = _read(run_dir)
        for record in chosen:
            record.status, record.previous = "accepted", previous[record.index]
            record.applied = plan_fingerprint(after, record.index)
            keep_french(run_dir, {after.scenes[record.index].shot.frame: record.after_fr})
        review.save(run_dir)


def _one(review: ShotReview, index: int) -> SceneReview:
    record = review.of(index)
    if record is None:
        raise ValueError("Aucune proposition pour cette scène.")
    return record


def keep(run_dir: Path, index: int) -> None:
    """Keep the plan of the scene as it is."""
    review = ShotReview.load(run_dir)
    record = _one(review, index)
    if record.status == "pending":
        record.status = "kept"
        review.save(run_dir)


def revert(run_dir: Path, settings: Settings, index: int) -> None:
    """The plan of before the acceptance.

    Raises:
        Refused: the scene changed since; nothing is written.
    """
    with run_lock(run_dir, "shots"):
        before, script = _read(run_dir)
        review = ShotReview.load(run_dir)
        record = _one(review, index)
        if (
            record.status != "accepted"
            or record.previous is None
            or index >= len(script.scenes)
            or record.applied != plan_fingerprint(script, index)
        ):
            raise Refused("La scène a changé depuis : l'ancien plan n'est plus remis.")
        staging = record.previous.get("staging")
        patch = _patch_of(index, record.previous["shot"], staging)
        _write(run_dir, settings, [patch], before, [] if staging else [index])
        _, after = _read(run_dir)
        record.status, record.fingerprint = "pending", plan_fingerprint(after, index)
        record.previous, record.applied = None, ""
        review.save(run_dir)
