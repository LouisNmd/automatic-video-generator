"""What the page says of an all-in-one run (#528): every sentence and amount is decided here, the front shows them."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from ..core import run_state as rs
from ..core.run_lock import locked_by
from ..core.run_state import STAGES
from ..engines.factcheck.fact_checker import FactCheckReport
from ..workflow.auto_state import AutoState, ReviewItem, total_cost
from ..workflow.validation import StageState

#: The stage a line of « À revoir » (or a stop) leads to, for the steps that are not stages.
_STAGE_OF = {"diagram": "keyframes", "titles": "publish"}
_LABELS = {
    "script": "Script",
    "factcheck": "Vérification",
    "hook": "Accroche",
    "voice": "Voix",
    "keyframes": "Scènes",
    "diagram": "Schéma animé",
    "titles": "Titres",
}


class AutoLine(BaseModel):
    """One line of « À revoir », leading to its stage and scene."""

    stage: str
    scene: int | None = None
    where: str
    text: str


class AutoView(BaseModel):
    state: Literal["running", "stopped", "done"]
    #: « Étape 5 sur 10 : Voix », « Vidéo non relue » or where it stopped.
    title: str
    #: Why it stopped and what to do.
    message: str | None = None
    #: The false claims a stop in « Vérification » is about.
    claims: list[str] = Field(default_factory=list)
    #: Stage to open from a stop.
    stop_stage: str | None = None
    cost: str
    #: The cost passed the highest estimate: shown in red. Nothing is stopped.
    over_budget: bool = False
    review: list[AutoLine] = Field(default_factory=list)


def _usd(value: float) -> str:
    return f"{value:.2f} $".replace(".", ",")


def _cost(run_dir: Path, state: AutoState) -> tuple[str, bool]:
    """The real cost since the chain first started, read now rather than at the last step."""
    spent = max(0.0, total_cost(run_dir) - state.base_usd)
    if spent > state.quote_high:
        return f"{_usd(spent)} dépensés : {_usd(spent - state.quote_high)} de plus que le maximum prévu", True
    low = f"{state.quote_low:.2f}".replace(".", ",")
    return f"{_usd(spent)} dépensés sur {low} à {_usd(state.quote_high)} prévus", False


def _line(item: ReviewItem) -> AutoLine:
    where = _LABELS.get(item.step, item.step)
    if item.scene is not None:
        where = f"Scène {item.scene + 1} · {where}"
    return AutoLine(stage=_STAGE_OF.get(item.step, item.step), scene=item.scene, where=where, text=item.text)


def unreviewed(run_dir: Path) -> bool:
    """The video was assembled by the chain and nobody has validated it."""
    try:
        validation = rs.RunState.load(run_dir).validations.get("assemble")
    except (OSError, ValueError):
        return False
    return validation is not None and validation.auto


def auto_view(run_dir: Path, stages: list[StageState]) -> AutoView | None:
    """None when there is nothing left to say: never run, reviewed, or finished by hand since it stopped."""
    state = AutoState.load(run_dir)
    if state is None:
        return None
    cost, over = _cost(run_dir, state)
    review = [_line(item) for item in state.review]
    if locked_by(run_dir) == "auto":
        title = f"Étape {state.step_number} sur {state.steps} : {state.step_label}"
        return AutoView(state="running", title=title, cost=cost, over_budget=over, review=review)
    if state.state == "done":
        if not unreviewed(run_dir):
            return None
        return AutoView(state="done", title="Vidéo non relue", cost=cost, over_budget=over, review=review)
    if (run_dir / rs.FINAL).exists():
        return None
    return _stopped(run_dir, stages, state, cost, over)


def _stopped(run_dir: Path, stages: list[StageState], state: AutoState, cost: str, over: bool) -> AutoView:
    view = AutoView(state="stopped", title="Arrêtée", cost=cost, over_budget=over)
    view.review = [_line(item) for item in state.review]
    step = state.stop_step or state.step
    stage = _STAGE_OF.get(step, step)
    passed = any(s.stage == stage and s.status in ("validated", "skipped") for s in stages)
    if state.stop_reason and not passed:
        view.title = f"Arrêtée à l'étape « {state.step_label} »"
        view.message = f"{state.stop_reason} Réglez le problème, puis « Reprendre d'une traite »."
        view.stop_stage = stage if stage in STAGES else None
    else:
        view.message = "Tout ce qui est fait est gardé. « Reprendre d'une traite » continue la suite."
    if view.stop_stage == "factcheck":
        report = FactCheckReport.load(run_dir / rs.FACTCHECK)
        false = [] if report is None else report.false_claims
        view.claims = [f"Scène {c.scene + 1} : « {c.claim} »" for c in false]
        nothing = "Rien n'a été payé pour la voix ni les images"
        if not (run_dir / rs.VOICE).exists() and nothing not in (view.message or ""):
            view.message = f"{view.message} {nothing}."
    return view


def finish_label(run_dir: Path) -> str | None:
    """The button of the header: a video not assembled yet can be finished in one go."""
    if (run_dir / rs.FINAL).exists() or locked_by(run_dir):
        return None
    return "Terminer d'une traite" if AutoState.load(run_dir) is None else "Reprendre d'une traite"


def list_label(run_dir: Path) -> str | None:
    """The signal of the video list: the page is never changed under the person's eyes."""
    state = AutoState.load(run_dir)
    if state is None or locked_by(run_dir):
        return None
    if state.state == "done":
        return "Non relue" if unreviewed(run_dir) else None
    return None if (run_dir / rs.FINAL).exists() else "D'une traite : arrêtée"
