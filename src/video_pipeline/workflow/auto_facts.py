"""A claim judged false during an all-in-one run (#527): rewrite, check the story still holds, then search again.

The verdict is never accepted over (``accept_factcheck`` is never used here). The corrected script is only written
once it is coherent: stopped before that, the script and its report stay as they were, and « Vérification » shows the
claim.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..connectors.claude import LLMClient
from ..core import costs
from ..core import run_state as rs
from ..core.config import Settings
from ..core.run_files import read_script
from ..core.run_state import RunState
from ..core.script_models import first_sentence
from ..engines.factcheck.fact_checker import FactCheckReport
from ..engines.hook.choice import read_choice
from ..engines.script import coherence
from ..engines.script.script_rewrite import REWRITE, Rewrite, SceneRewrite, apply_rewrite
from . import editing, hook_choice, writing
from .auto_state import AutoState
from .validation import validate_stage

#: A first rewrite, then one more with what the check found wrong.
ATTEMPTS = 2


class AutoStopped(RuntimeError):
    """The chain cannot go on; the message says why and what to do."""


def instructions(report: FactCheckReport) -> str:
    """The request made to the rewriter, built by the code from the false claims."""
    lines = [
        f"Scène {c.scene + 1} : l'affirmation « {c.claim} » est fausse. {c.explanation}"
        + (f" Correction proposée : « {c.correction} »" if c.correction else "")
        for c in report.false_claims
    ]
    return (
        "La vérification des faits a jugé faux ceci :\n"
        + "\n".join(lines)
        + "\nCorrige ces faits en gardant le ton. Ne touche aux scènes voisines que si le raccord l'exige. "
        "N'ajoute aucun fait nouveau."
    )


def _rewrite(settings: Settings, run_dir: Path, asked: str, own_hook: bool) -> tuple[list[SceneRewrite], str]:
    proposal = Rewrite.model_validate(writing.rewrite_points(settings, run_dir, asked, include_points=False))
    scenes = [s for s in proposal.scenes if not (own_hook and s.index == 0)]
    if proposal.refused or not scenes:
        return [], proposal.refused or "aucune phrase n'a été changée"
    return scenes, ""


def correct(settings: Settings, run_dir: Path, state: AutoState) -> None:
    """Write a coherent script without the false claims of ``factcheck.json``. The claims are searched again by the
    caller, who only pays once the story holds.

    Raises:
        AutoStopped: the sentence is Louis's own, the subject does not stand without the claim, or the story is
            still incoherent after a second rewrite.
    """
    report = FactCheckReport.load(run_dir / rs.FACTCHECK)
    raw = read_script(run_dir)
    choice = read_choice(run_dir)
    own_hook = choice is not None and choice.kind == "edited"
    if own_hook and any(c.scene == 0 for c in report.false_claims):
        raise AutoStopped(
            "La phrase d'accroche que vous avez écrite contient un fait jugé faux : elle n'est jamais réécrite "
            "toute seule. Corrigez-la à l'étape Vérification."
        )
    asked = instructions(report)
    reproaches: list[str] = []
    topic = RunState.load(run_dir).topic
    for _ in range(ATTEMPTS):
        again = "\n\nLa réécriture précédente ne tenait pas : " + " ; ".join(reproaches) if reproaches else ""
        scenes, refused = _rewrite(settings, run_dir, asked + again, own_hook)
        if refused:
            reproaches = [refused]
            continue
        new = apply_rewrite(raw, scenes)
        if any(s.index == 0 for s in scenes):
            new["hook"] = first_sentence(str(new["scenes"][0]["text"]))
        check = editing.check_script(new, settings)
        if not check.valid:
            reproaches = [check.error or "script invalide"]
            continue
        with costs.context(run_dir, "factcheck"):
            judged = coherence.check(LLMClient(settings), settings, topic, raw, new)
        if not judged.subject_holds:
            raise AutoStopped(
                "Sans l'affirmation jugée fausse, le sujet ne tient plus : "
                + " ".join(judged.reproaches)
                + " Rien n'a été payé pour la voix ni les images."
            )
        if not judged.coherent:
            reproaches = judged.reproaches or ["le récit ne s'enchaîne plus"]
            continue
        _apply(settings, run_dir, raw, new, judged, scenes, state)
        return
    raise AutoStopped(
        "Le script corrigé ne tient pas, même après une seconde réécriture : "
        + " ; ".join(reproaches)
        + ". Rien n'a été payé pour la voix ni les images : corrigez à l'étape Vérification."
    )


def _apply(
    settings: Settings,
    run_dir: Path,
    raw: dict[str, Any],
    new: dict[str, Any],
    judged: coherence.Coherence,
    scenes: list[SceneRewrite],
    state: AutoState,
) -> None:
    if judged.essentials is not None:
        new["essentials"] = [e.model_dump(mode="json") for e in judged.essentials]
    if judged.plan is not None:
        new["plan"] = judged.plan.model_dump(mode="json")
    editing.save_edited(run_dir, settings, raw, new)
    # The text is no longer the one that was validated, by the person or not: nobody has read this one.
    validate_stage(run_dir, settings, "script", auto=True)
    # The proposal is applied: nothing is left for the person to accept.
    (run_dir / REWRITE).unlink(missing_ok=True)
    if any(scene.index == 0 for scene in scenes):
        hook_choice.retext(run_dir, str(new["scenes"][0]["text"]))
    for scene in scenes:
        state.add("factcheck", f"Avant : « {scene.before} » Après : « {scene.after} »", "fait corrigé", scene.index)
