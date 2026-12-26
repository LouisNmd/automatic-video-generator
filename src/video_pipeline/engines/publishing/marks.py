"""« Marquer comme publiée »: Louis posts by hand, then records it (and the link) in ``manifest.json``."""

from __future__ import annotations

from pathlib import Path

from ...core.run_lock import run_lock
from ...core.run_state import Publication, RunState
from .kit import PLATFORMS, check_link

#: The way a publication was made (the API upload was removed: see :mod:`video_pipeline.engines.publishing`).
MANUAL = "manual"


def mark_published(run_dir: Path, platform: str, url: str = "", sources: bool = False) -> Publication:
    """Record that the video is published on ``platform``, with an optional link. Under the run lock."""
    if platform not in PLATFORMS:
        raise ValueError(f"Plateforme inconnue : {platform}")
    link = check_link(platform, url) if url.strip() else ""
    with run_lock(run_dir, "published"):
        state = RunState.load(run_dir)
        publication = Publication(platform=platform, url=link, status="publiée", method=MANUAL, sources=sources)
        state.published[platform] = publication
        state.save(run_dir)
    return publication


def unmark_published(run_dir: Path, platform: str) -> bool:
    """Remove the mark (a wrong click). Returns whether there was one. Under the run lock."""
    if platform not in PLATFORMS:
        raise ValueError(f"Plateforme inconnue : {platform}")
    with run_lock(run_dir, "published"):
        state = RunState.load(run_dir)
        removed = state.published.pop(platform, None) is not None
        if removed:
            state.save(run_dir)
    return removed
