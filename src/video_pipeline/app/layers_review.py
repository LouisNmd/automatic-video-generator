"""The « Dessins à vérifier » of a run (#275): drawings the automatic check refused and that were kept all the same.

One list for the whole run, computed on the server from ``visuals/layers/index.json`` (the front reads it and
computes nothing). Only the drawings a scene uses today are listed, with its mode and plan type (#297): the others
stay on disk, and come back with the old plan. A drawing the person already kept (``origin == "kept"``), a drawing
of the removed « gesture » plan and a drawing without file are never listed. Free: no network, nothing written.
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, Field

from ..core import run_state as rs
from ..core.config import Settings
from ..core.drawings import LEGACY_KINDS, layer_name, relative_file
from ..core.hashing import sha256_file
from ..core.scene2d_choices import load_choices, resolved_mode
from ..engines.images.layers.generator import LAYERS_DIR, LayerGenerator

__all__ = ["ReviewItem", "layers_review"]


class ReviewItem(BaseModel):
    id: str
    #: French name shown on screen.
    name: str = ""
    kind: str
    #: Displayed numbers (1-based) of the scenes that use the drawing.
    scenes: list[int] = Field(default_factory=list)
    #: Why the check refused it, in French.
    reasons: list[str] = Field(default_factory=list)
    #: Path under the run folder, and a version for the cache (the picture the person judges).
    file: str | None = None
    version: str | None = None


def _used_today(run_dir: Path, settings: Settings) -> dict[str, list[int]]:
    """For every drawing, the 2D scenes (0-based) whose current plan type needs it; empty without a readable script."""
    visuals = run_dir / rs.VISUALS_DIR
    try:
        raw = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))
        choices = load_choices(visuals).scenes
        in_2d = {i for i, scene in enumerate(raw["scenes"]) if resolved_mode(scene, choices.get(str(i))) == "2d"}
        specs, _, _ = LayerGenerator(settings).specs(raw, in_2d, visuals, None)
    except Exception:  # an unreadable script must not stop a page from opening
        return {}
    return {spec.id: sorted(spec.scenes) for spec in specs}


def layers_review(run_dir: Path, settings: Settings) -> list[ReviewItem]:
    """The drawings to check, in the order of their first scene."""
    visuals = run_dir / rs.VISUALS_DIR
    try:
        index = LayerGenerator.load_index(visuals)
    except Exception:  # an unreadable index must not stop a page from opening
        return []
    used = _used_today(run_dir, settings)
    found: list[ReviewItem] = []
    for layer_id, entry in index.layers.items():
        if entry.kind in LEGACY_KINDS or not entry.refused or layer_id not in used:
            continue
        path = visuals / LAYERS_DIR / entry.file
        if not path.is_file():
            continue
        found.append(
            ReviewItem(
                id=layer_id,
                name=layer_name(layer_id, str(entry.kind), used[layer_id], {}),
                kind=str(entry.kind),
                scenes=[i + 1 for i in used[layer_id]],
                reasons=list(entry.refusals),
                file=f"{rs.VISUALS_DIR}/{relative_file(entry.file)}",
                version=sha256_file(path)[:12],
            )
        )
    return sorted(found, key=lambda item: (item.scenes[:1] or [10**6], item.id))
