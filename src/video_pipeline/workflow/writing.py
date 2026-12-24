"""The stages that write or read texts with Claude: the pipeline holds the lock and the listener."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from loguru import logger

from ..connectors.claude import LLMClient
from ..core import costs, events
from ..core import run_state as rs
from ..core.config import Settings
from ..core.files import write_json_atomic
from ..core.french_texts import keep_french
from ..core.run_files import checked_script, load_script
from ..core.run_state import RunState, run_settings
from ..core.script_models import Script
from ..core.script_rules import validate_script
from ..engines.hook.choice import read_choice
from ..engines.hook.hook_engine import run_hook
from ..engines.hook.models import HookError
from ..engines.script.motion_writer import MotionWriter, apply_motions
from ..engines.script.plan_writer import PlanWriter
from ..engines.script.proofreader import Proofreader
from ..engines.script.script_generator import Idea, ScriptGenerator
from ..engines.script.script_review import ReviewRecord, ScriptReviewer, texts_hash
from ..engines.script.script_rewrite import REWRITE, Rewrite, apply_rewrite, build_proposal
from ..engines.titles.title_engine import TitleError, run_titles


def own_duration(state: RunState) -> dict[str, Any]:
    """``duration=`` for the generator, only when the video has its own (the settings' one otherwise)."""
    return {} if state.target_duration is None else {"duration": state.target_duration}


def own_idea(state: RunState) -> dict[str, Any]:
    """``idea=`` for the generator, only when the video has one."""
    idea = Idea(state.angle, state.context, state.emotion)
    return {} if idea == Idea() else {"idea": idea}


def write_motion(
    settings: Settings,
    writer: Callable[[], MotionWriter],
    run_dir: Path,
    scenes: set[int] | None,
    force: bool,
    hint: str | None,
    propose: bool,
) -> Path | dict[str, Any]:
    """The motion of the scenes that have none (see ``Pipeline.write_motion``)."""
    raw = checked_script(run_dir)
    script: Script = load_script(raw)
    count = len(script.scenes)
    asked = set(range(count)) if scenes is None else set(scenes)
    outside = sorted(i for i in asked if not 0 <= i < count)
    if outside:
        raise ValueError(f"Scènes inconnues : {', '.join(map(str, outside))} (le script en a {count})")
    targets = sorted(i for i in asked if force or not script.scenes[i].shot.motion.strip())
    events.step("motion", "started")
    if not targets:
        logger.info("Toutes les scènes demandées ont déjà un mouvement : rien à écrire (--force pour les refaire).")
        events.step("motion", "done", detail="rien à écrire")
        return {"motions": {}} if propose else run_dir
    try:
        logger.info(f"Mouvement à écrire (Claude) pour les scènes {', '.join(map(str, targets))}")
        with costs.context(run_dir, "motion"):
            motion_writer = writer()
            motions = motion_writer.write(script, targets, hint)
        keep_french(run_dir, motion_writer.french)
        if propose:
            events.step("motion", "done", detail=f"{len(motions)} proposition(s)")
            return {
                "motions": {str(i): text for i, text in motions.items()},
                "motions_fr": {str(i): motion_writer.french.get(text, "") for i, text in motions.items()},
            }
        original = run_dir / rs.SCRIPT_ORIGINAL
        if not original.exists():
            # Kept once, like the first edit of the app: the script as it was generated.
            original.write_text((run_dir / rs.SCRIPT).read_text(encoding="utf-8"), encoding="utf-8")
        write_json_atomic(run_dir / rs.SCRIPT, apply_motions(raw, motions))
    except Exception as e:
        events.step("motion", "failed", error=str(e))
        raise
    events.step("motion", "done", detail=f"{len(motions)} scène(s)")
    logger.success(f"Mouvement écrit pour {len(motions)} scène(s) dans {run_dir / rs.SCRIPT}")
    logger.info(
        "Rien n'a été payé pour les images ni les clips. Les clips de ces scènes seront refaits "
        "à la prochaine animation, sur demande explicite."
    )
    return run_dir


def propose_plan(settings: Settings, run_dir: Path, index: int) -> dict[str, Any]:
    """The shot and staging proposed for one scene; nothing is saved."""
    run_dir = run_dir.resolve()
    script = load_script(checked_script(run_dir))
    if not 0 <= index < len(script.scenes):
        raise ValueError(f"Scène {index + 1} inconnue")
    if not script.scenes[index].text.strip():
        raise ValueError(f"Écrivez d'abord le texte de la scène {index + 1}, puis enregistrez.")
    events.step("motion", "started")
    try:
        with costs.context(run_dir, "script"):
            plan = PlanWriter(settings).write(script, index)
    except Exception as e:
        events.step("motion", "failed", error=str(e))
        raise
    events.step("motion", "done", detail="1 proposition")
    french = {plan.shot.frame: plan.frame_fr, plan.shot.motion: plan.shot.motion_fr}
    keep_french(run_dir, french)
    return {
        "scene": index,
        **plan.model_dump(mode="json", exclude_none=True),
        "frame_fr": plan.frame_fr,
        "motion_fr": plan.shot.motion_fr,
    }


def review(reviewer: Callable[[], ScriptReviewer], run_dir: Path) -> dict[str, Any]:
    """Read the script as a viewer and save ``review.json``."""
    run_dir = run_dir.resolve()
    raw = checked_script(run_dir)
    events.step("review", "started")
    try:
        with costs.context(run_dir, "script"):
            record = reviewer().record(raw, run_dir)
    except Exception as e:
        events.step("review", "failed", error=str(e))
        raise
    detail = f"{len(record.review.issues)} point(s) flou(s)" if record.has_findings else "rien à signaler"
    events.step("review", "done", detail=detail)
    return record.model_dump()


def rewrite_points(settings: Settings, run_dir: Path, instructions: str, include_points: bool) -> dict[str, Any]:
    """Propose a rewrite and save ``rewrite.json``; nothing is applied."""
    raw = checked_script(run_dir)
    record = ReviewRecord.load(run_dir / rs.REVIEW)
    current = record is not None and record.texts_hash == texts_hash(raw)
    review = record.review if include_points and current and record and record.has_findings else None
    if review is None and not instructions:
        if not current:
            raise ValueError("Pas de relecture à jour : lancez « Relire » d'abord, ou écrivez une consigne.")
        raise ValueError("La relecture n'a rien signalé : il n'y a rien à réécrire sans consigne.")
    state = RunState.load(run_dir)
    settings = run_settings(state, settings)
    script = load_script(raw)
    events.step("rewrite", "started")
    with costs.context(run_dir, "script"):
        answer = ScriptGenerator(settings).rewrite_points(
            script, review, state.topic, state.brief, instructions, **own_idea(state)
        )
    if answer is None:
        events.step("rewrite", "failed", error="la réécriture a échoué")
        raise ValueError("La réécriture a échoué : réessayez.")
    flagged = review is not None and any(issue.scene == 0 for issue in review.issues)
    proposal = build_proposal(raw, answer, instructions, read_choice(run_dir) is not None, flagged)
    old_problems = validate_script(script, settings, require_motion=True)
    new = load_script(apply_rewrite(raw, proposal.scenes))
    added = [p for p in validate_script(new, settings, require_motion=True) if p not in old_problems]
    if added:
        proposal = Rewrite(refused="règles non respectées : " + " ; ".join(added), instructions=instructions)
    write_json_atomic(run_dir / REWRITE, proposal.model_dump())
    events.step("rewrite", "done", detail=proposal.refused or f"{len(proposal.scenes)} scène(s) proposée(s)")
    return proposal.model_dump()


def proofread(settings: Settings, run_dir: Path) -> dict[str, Any]:
    """Propose corrections and save ``proofreading.json``."""
    run_dir = run_dir.resolve()
    raw = checked_script(run_dir)
    events.step("proofread", "started")
    try:
        with costs.context(run_dir, "script"):
            record = Proofreader(LLMClient(settings), settings).check(raw, run_dir)
    except Exception as e:
        events.step("proofread", "failed", error=str(e))
        raise
    found = len(record.fixes)
    events.step("proofread", "done", detail=f"{found} proposition(s)" if found else "aucune faute trouvée")
    return record.model_dump()


def titles(settings: Settings, run_dir: Path) -> dict[str, Any]:
    """Propose titles and write ``titles.json``."""
    run_dir = run_dir.resolve()
    events.step("titles", "started")
    try:
        result = run_titles(run_dir, settings)
    except TitleError as e:
        events.step("titles", "failed", error=str(e))
        raise
    events.step("titles", "done", detail=f"{len(result.finalists)} proposition(s)")
    return {"ok": True, **result.model_dump()}


def hook(settings: Settings, run_dir: Path) -> dict[str, Any]:
    """Find the hooks and write ``hook.json``."""
    run_dir = run_dir.resolve()
    events.step("hook", "started")
    try:
        result = run_hook(run_dir, settings)
    except HookError as e:
        logger.warning(f"Accroche : {e} Le script n'a pas été modifié.")
        events.step("hook", "failed", error=str(e))
        return {"ok": False, "warning": str(e)}
    detail = "sujet faible" if result.weak_subject else f"{len(result.finalists)} finaliste(s)"
    events.step("hook", "done", detail=detail)
    return {"ok": True, **result.model_dump()}
