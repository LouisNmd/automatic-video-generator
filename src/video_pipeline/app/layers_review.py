"""The « Dessins à vérifier » of a run (#275): drawings the automatic check refused and that were kept all the same.

One list for the whole run, computed on the server from ``visuals/layers/index.json`` (the front reads it and
computes nothing). A drawing the person already kept (``origin == "kept"``), a drawing of the removed « gesture » plan
and a drawing without file are never listed. Free: no network, nothing written.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, Field

from .. import run_state as rs
from ..layers.generator import LAYERS_DIR, LayerGenerator
from ..layers.models import LEGACY_KINDS
from ..visuals.images import sha256

__all__ = ["ReviewItem", "layers_review"]


class ReviewItem(BaseModel):
    id: str
    kind: str
    #: Displayed numbers (1-based) of the scenes that use the drawing.
    scenes: list[int] = Field(default_factory=list)
    #: Why the check refused it, in French.
    reasons: list[str] = Field(default_factory=list)
    #: Path under the run folder, and a version for the cache (the picture the person judges).
    file: str | None = None
    version: str | None = None
    #: True when other scenes use it too: redrawing it changes all of them.
    shared: bool = False


def layers_review(run_dir: Path) -> list[ReviewItem]:
    """The drawings to check, in the order of their first scene."""
    visuals = run_dir / rs.VISUALS_DIR
    try:
        index = LayerGenerator.load_index(visuals)
    except Exception:  # an unreadable index must not stop a page from opening
        return []
    found: list[ReviewItem] = []
    for layer_id, entry in index.layers.items():
        if entry.kind in LEGACY_KINDS or not entry.refused:
            continue
        path = visuals / LAYERS_DIR / entry.file
        if not path.is_file():
            continue
        found.append(
            ReviewItem(
                id=layer_id,
                kind=str(entry.kind),
                scenes=[i + 1 for i in entry.scenes],
                reasons=list(entry.refusals),
                file=f"{rs.VISUALS_DIR}/{LAYERS_DIR}/{entry.file}",
                version=sha256(path)[:12],
                shared=len(entry.scenes) > 1,
            )
        )
    return sorted(found, key=lambda item: (item.scenes[:1] or [10**6], item.id))
