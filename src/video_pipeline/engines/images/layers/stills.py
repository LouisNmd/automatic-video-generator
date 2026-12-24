"""The still image of a scene, composed from its drawings for free; the person's own image wins."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from loguru import logger

from ....core.config import Settings, resource_path
from ....core.drawings import LayersIndex, SceneLayers
from ....core.hashing import sha256_file, sha256_text
from ....core.run_files import load_script
from ....core.script_models import Script
from ....core.staging import Recipe
from ..visuals import KeyframeGenerator, history
from ..visuals.images import add_label
from ..visuals.models import COMPOSED, MANUAL, ImageEntry
from .report import LayersReport
from .specs import LayerSpec

IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")
#: Where the person's still goes when the composed one replaces it.
REPLACED_DIR = "_remplacées"


def layer_key(*parts: str) -> str:
    return sha256_text("\n".join(parts))[:16]


def compose_pass(
    settings: Settings,
    recipes_of: Callable[[Script, Path], list[Recipe | None]],
    raw_script: dict[str, Any],
    used: list[int],
    specs: list[LayerSpec],
    visuals_dir: Path,
    layers_dir: Path,
    index: LayersIndex,
    report: LayersReport,
) -> None:
    """Compose, for free, the image of every scene whose drawings are all made (« to check » ones included)."""
    # Late: they load NumPy and OpenCV, which saying what a still is does not need.
    from ...motion2d.layer import load_bgr
    from .analysis import save_png
    from .compose import compose_still

    script = load_script(raw_script)
    recipes = recipes_of(script, visuals_dir)
    visuals = KeyframeGenerator.load_index(visuals_dir)
    label = settings.visuals.label
    for i in used:
        scene_specs_ = [s for s in specs if i in s.scenes]
        entries = [index.layers.get(s.id) for s in scene_specs_]
        if any(e is None for e in entries):
            continue
        recipe, scene = recipes[i], script.scenes[i]
        assert recipe is not None and scene.staging is not None
        files = [layers_dir / e.file for e in entries if e is not None]
        key = layer_key(recipe, scene.staging.framing, label, *(sha256_file(f) for f in files))
        existing = next(
            (visuals_dir / f"scene_{i:02d}{s}" for s in IMAGE_SUFFIXES if (visuals_dir / f"scene_{i:02d}{s}").exists()),
            None,
        )
        previous = visuals.scenes.get(str(i))
        layer_ids = [s.id for s in scene_specs_]
        # The scene is playable as soon as its drawings are accepted, whatever the state of its still image
        # (#218): a still dropped by hand only keeps the still, it never keeps the scene from moving.
        reason = still_kept_reason(existing, previous, key)
        # An object scene keeps the key frame it had: « Image fixe » must give it back (#289).
        made_apart = previous is not None and previous.kind != COMPOSED
        if reason is None and existing is not None and scene.staging.subject == "object" and made_apart:
            index.scenes[str(i)] = SceneLayers(recipe=recipe, layers=layer_ids)
            continue
        if reason == "unchanged":
            index.scenes[str(i)] = SceneLayers(recipe=recipe, layers=layer_ids, composed_key=key)
            continue
        if reason is not None:
            if str(i) not in index.scenes:  # said once, not at every run
                logger.info(f"scène {i + 1} : image fixe conservée ({reason}) ; animée avec ses calques")
                report.kept_stills.append(i)
            index.scenes[str(i)] = SceneLayers(recipe=recipe, layers=layer_ids)
            continue
        frame = compose_still(load_bgr(files[0]))
        target = visuals_dir / f"scene_{i:02d}.png"
        if previous is not None and previous.kind != COMPOSED:
            history.archive(visuals_dir, target.with_suffix(""), previous)  # a paid or dropped still is kept (#238)
        for suffix in IMAGE_SUFFIXES:
            target.with_suffix(suffix).unlink(missing_ok=True)
        save_png(target, frame)
        if label:
            labelled = target.with_name(target.stem + ".labelled.png")
            add_label(target, labelled, label, resource_path(settings.captions.fonts_dir))
            os.replace(labelled, target)
        visuals.scenes[str(i)] = ImageEntry(
            key=key, file=target.name, kind=COMPOSED, sha256=sha256_file(target), prompt=""
        )
        index.scenes[str(i)] = SceneLayers(recipe=recipe, layers=layer_ids, composed_key=key)
        report.composed.append(i)
    KeyframeGenerator.save_index(visuals_dir, visuals)


def move_still_aside(visuals_dir: Path, scene: int) -> list[str]:
    """Move the still image of a scene to ``_remplacées/`` (never deleted); returns the names it now has."""
    moved: list[str] = []
    spare = visuals_dir / REPLACED_DIR
    for suffix in IMAGE_SUFFIXES:
        old = visuals_dir / f"scene_{scene:02d}{suffix}"
        if not old.exists():
            continue
        spare.mkdir(exist_ok=True)
        target = spare / old.name
        n = 1
        while target.exists():
            n += 1
            target = spare / f"{old.stem}.{n}{old.suffix}"
        os.replace(old, target)
        moved.append(target.name)
        history.record(
            visuals_dir,
            old.with_suffix(""),
            target,
            KeyframeGenerator.load_index(visuals_dir).scenes.get(str(scene)),
        )
    return moved


def still_kept(visuals_dir: Path, scene: int) -> str | None:
    """Why the still image of a scene is not the composed one (None when it is, or when there is none)."""
    existing = next(
        (
            visuals_dir / f"scene_{scene:02d}{s}"
            for s in IMAGE_SUFFIXES
            if (visuals_dir / f"scene_{scene:02d}{s}").exists()
        ),
        None,
    )
    if existing is None:
        return None
    previous = KeyframeGenerator.load_index(visuals_dir).scenes.get(str(scene))
    reason = still_kept_reason(existing, previous, "")
    return reason if reason not in (None, "unchanged") else None


def still_kept_reason(existing: Path | None, previous: ImageEntry | None, key: str) -> str | None:
    """Why the still image of a scene is kept as it is: None = compose it, ``"unchanged"`` = already composed.

    Only an image this program made (``GENERATED`` or ``COMPOSED`` with the hash it recorded) is replaced; any
    other file is the user's and wins (CLAUDE.md, « les fichiers édités à la main gagnent »).
    """
    if existing is None:
        return None
    if previous is None:
        return "image déposée à la main : aucune entrée dans l'index des images"
    if sha256_file(existing) != previous.sha256:
        return "image déposée à la main : le fichier a changé depuis son enregistrement"
    if previous.kind == MANUAL:
        return "image déposée à la main : marquée comme telle dans l'index des images"
    if previous.kind == COMPOSED and previous.key == key:
        return "unchanged"
    return None
