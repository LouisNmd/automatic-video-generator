"""The stages about one video's pictures: the pipeline holds the lock and the listener."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core import costs, events
from ..core import run_state as rs
from ..core.config import Settings
from ..core.run_files import checked_script, load_script
from ..core.script_models import Script
from ..engines.images import image_texts
from ..engines.images.archive import queries as archive_queries
from ..engines.images.image_rewriter import ImageRewriter
from ..engines.images.shot_review import ShotReviewer
from . import first_image


def _held(run_dir: Path, settings: Settings, script: Script) -> dict[int, str]:
    """Scene 1 while its dedicated plan is still to be written (#467): a proposal would be replaced right after."""
    raw = script.model_dump(mode="json", exclude_none=True)
    if first_image.due(run_dir, settings, raw, explicit=True) != "call":
        return {}
    return {0: "première image : son plan est écrit au moment du dessin"}


def image_text(
    settings: Settings, run_dir: Path, index: int, hint: str | None, french: dict[str, str] | None
) -> dict[str, Any]:
    """Rewrite or translate the texts of one scene's drawing."""
    settings = rs.settings_of_run(run_dir, settings)
    script = load_script(checked_script(run_dir))
    if not 0 <= index < len(script.scenes):
        raise ValueError(f"Scène {index + 1} inconnue")
    plan = image_texts.drawing(settings, run_dir / rs.VISUALS_DIR, script, index)
    writer = ImageRewriter(settings)
    events.step("motion", "started")
    try:
        with costs.context(run_dir, "script"):
            proposal = None
            if hint is not None:
                proposal = writer.rewrite(run_dir, script, index, plan, hint)
            elif french:
                proposal = writer.from_french(run_dir, plan, french)
            else:
                writer.to_french(run_dir, plan)
    except Exception as e:
        events.step("motion", "failed", error=str(e))
        raise
    if proposal is not None:
        image_texts.save_proposal(run_dir, index, proposal)
    events.step("motion", "done", detail="1 proposition" if proposal else "traduction")
    return {"scene": index, "proposal": proposal.model_dump() if proposal else None}


def queries_for_archive(settings: Settings, run_dir: Path, scene: int) -> dict[str, Any]:
    """Search words for an archive picture of one scene."""
    run_dir = run_dir.resolve()
    script = load_script(checked_script(run_dir))
    if not 0 <= scene < len(script.scenes):
        raise ValueError(f"Scène {scene + 1} inconnue")
    with costs.context(run_dir, "visuals"), costs.scene(scene):
        queries = archive_queries.propose(settings, script, scene)
    return {"scene": scene, "queries": queries}


def shot_review(settings: Settings, run_dir: Path) -> dict[str, Any]:
    """Read the images again and write ``shot_review.json``."""
    settings = rs.settings_of_run(run_dir, settings)
    script = load_script(checked_script(run_dir))
    events.step("shots", "started")
    try:
        with costs.context(run_dir, "script"):
            result = ShotReviewer(settings).review(run_dir, script, _held(run_dir, settings, script))
    except Exception as e:
        events.step("shots", "failed", error=str(e))
        raise
    weak = sum(not s.strong for s in result.scenes)
    events.step("shots", "done", detail=f"{weak} image(s) à renforcer")
    return {"weak": weak, **result.model_dump(mode="json")}
