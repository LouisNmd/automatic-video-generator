"""The « Accroche » stage in the app (#189): the finalists, the choice, the fact-check of the changed scenes.

The front shows, the server computes. Running the engine goes through the generic stage route
(``POST /api/runs/{run}/stages/hook/run``, paid, 409 + plan until ``confirmed``). Choosing is free: it only writes the
script (atomic, under ``run.lock``, the first version kept in ``script.original.json``). Checking the changed scenes
again is paid (409 + plan until ``confirmed``) and checks only those scenes.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException
from loguru import logger
from pydantic import BaseModel, Field

from ...core import run_files
from ...core import run_state as rs
from ...core.config import Settings
from ...core.run_lock import RunLockedError, run_lock
from ...core.script_models import hook_sentence
from ...core.staging import RECIPE_LABELS, candidates
from ...engines.hook import choice as hook_store
from ...engines.hook.choice import HookChoice, Reverification
from ...engines.hook.hook_engine import read_history
from ...engines.hook.models import HookEntry, HookResult
from ...workflow import editing, hook_choice
from ...workflow.hook_choice import EditView
from ...workflow.planning import Plan, plan_scene_check, plan_stage
from ...workflow.validation import StageState, stage_states
from ..jobs import JobView

__all__ = ["register"]


class Finalist(BaseModel):
    entry: HookEntry
    #: The plan type the scene would get (``RECIPE_LABELS``), computed by the engine; empty when none fits.
    recipe: str = ""
    recipe_label: str = ""
    #: Number of edits asked of the script, of which the essential ones.
    edit_count: int = 0
    essential_count: int = 0
    #: Before / after of each edit, against the script as it is now.
    edits: list[EditView] = Field(default_factory=list)


class HookView(BaseModel):
    #: False when the engine has not run (or ``hook.enabled`` is off).
    enabled: bool
    found: bool
    #: ``hook.json`` exists but cannot be read: it is kept, and this is not « no search yet ».
    unreadable: bool = False
    weak_subject: bool = False
    reason: str = ""
    warnings: list[str] = Field(default_factory=list)
    #: The hook the script has now (first sentence of scene 0, with its closing mark).
    current: str = ""
    #: What scene 0 says after it.
    rest: str = ""
    finalists: list[Finalist] = Field(default_factory=list)
    #: The hook the script had when the engine ran, as a card (None when it is already one of the finalists).
    current_card: Finalist | None = None
    #: Every candidate with its reason (kept or refused): « pourquoi cette accroche a été écartée ».
    others: list[HookEntry] = Field(default_factory=list)
    #: Finalists of the earlier searches (oldest first): kept, consultable, not choosable.
    previous: list[list[HookEntry]] = Field(default_factory=list)
    choice: HookChoice | None = None
    reverification: Reverification
    #: True when the script before the choice is kept (« revenir au texte d'avant »).
    can_revert: bool = False
    #: What « Vérifier cette phrase » costs, offered for a sentence the person wrote and kept unchecked (#465).
    check_usd: float | None = None
    stage: StageState | None = None


class ChoiceRequest(BaseModel):
    kind: Literal["finalist", "edited", "current"]
    entry_id: int | None = None
    #: The person's own sentence (``edited``).
    text: str | None = None
    #: Indexes of the edits accepted, one by one (the others are refused).
    accepted_edits: list[int] = Field(default_factory=list)


class ChoiceResult(BaseModel):
    choice: HookChoice
    check: editing.ScriptCheck
    reverification: Reverification
    stages: list[StageState]
    #: What checking the changed scenes again costs (nothing is paid here).
    plan: Plan
    #: Said when the voice (the whole take) and the image of scene 0 exist and are now to be redone.
    voice_warning: str | None = None


class ReverifyRequest(BaseModel):
    confirmed: bool = False


def _finalist(entry: HookEntry, raw: dict[str, Any]) -> Finalist:
    found = candidates(entry.staging)
    recipe = found[0] if found else None
    return Finalist(
        entry=entry,
        edits=hook_choice.edit_views(raw, entry),
        recipe=recipe or "",
        recipe_label=RECIPE_LABELS[recipe] if recipe else "",
        edit_count=len(entry.edits),
        essential_count=sum(1 for e in entry.edits if e.essential),
    )


def _view(run_dir: Path, settings: Settings) -> HookView:
    result = HookResult.load(run_dir)
    cause = "" if result is not None else HookResult.unreadable(run_dir)
    if cause:
        logger.warning(f"{run_dir.name} : hook.json illisible : {cause}")
    choice = hook_store.read_choice(run_dir)
    try:
        raw = run_files.read_script(run_dir)
        scenes = raw.get("scenes") or [{}]
        parts = hook_sentence(str(scenes[0].get("text", "")))
        current, rest = parts.sentence, parts.rest
    except ValueError:
        raw, current, rest = {}, "", ""
    view = HookView(
        enabled=settings.hook.enabled,
        found=result is not None,
        unreadable=bool(cause),
        current=current,
        rest=rest,
        choice=choice,
        reverification=hook_store.reverification(run_dir, choice),
        can_revert=(run_dir / hook_choice.HOOK_BEFORE).exists(),
        stage=next((s for s in stage_states(run_dir, settings) if s.stage == "hook"), None),
    )
    if view.reverification.status == "own_words":
        check = plan_scene_check(run_dir, settings, 0)
        view.check_usd = check.usd_high if check.paid else None
    if result is not None:
        # What a choice starts from: the edits apply to it, not to the text of an earlier choice (#465).
        if raw:
            raw = hook_choice.base_of(run_dir)[0]
        by_id = {e.id: e for e in result.entries}
        view.weak_subject, view.reason, view.warnings = result.weak_subject, result.reason, result.warnings
        view.finalists = [_finalist(by_id[i], raw) for i in result.finalists]
        view.previous = read_history(run_dir)
        old = next((e for e in result.entries if e.source == "current"), None)
        if old is not None and old.id not in result.finalists:
            view.current_card = _finalist(old, raw)
        view.others = [e for e in result.entries if e.id not in result.finalists]
    return view


def _voice_warning(run_dir: Path) -> str | None:
    if not (run_dir / rs.VOICE).exists():
        return None
    return (
        "La voix existe déjà : changer l'accroche refait la voix entière (prise unique), avec son coût, et l'image "
        "de la scène 1. Rien n'est effacé : les anciens fichiers restent en cache."
    )


def register(
    app: FastAPI,
    run_path: Callable[[str], Path],
    editable: Callable[[str], Path],
    settings: Callable[[], Settings],
    start: Callable[..., JobView],
    needs_confirmation: Callable[[Plan], Any],
) -> None:
    def _settings_of(run_dir: Path) -> Settings:
        return rs.settings_of_run(run_dir, settings())

    @app.get("/api/runs/{run}/hook", response_model=HookView)
    def hook_view(run: str) -> HookView:
        run_dir = run_path(run)
        return _view(run_dir, _settings_of(run_dir))

    @app.put("/api/runs/{run}/hook/choice", response_model=ChoiceResult)
    def hook_choose(run: str, body: ChoiceRequest) -> ChoiceResult:
        """Choose a finalist (with the edits accepted one by one), the person's own wording, or keep the hook."""
        run_dir = editable(run)
        cfg = _settings_of(run_dir)
        try:
            with run_lock(run_dir, "hook-choice"):
                before = bool((run_dir / rs.VOICE).exists())
                choice, check = hook_choice.choose(
                    run_dir, cfg, body.kind, body.entry_id, body.text, body.accepted_edits
                )
                states = stage_states(run_dir, cfg)
        except RunLockedError as e:
            raise HTTPException(409, str(e)) from e
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        return ChoiceResult(
            choice=choice,
            check=check,
            reverification=hook_store.reverification(run_dir, choice),
            stages=states,
            plan=plan_stage(run_dir, cfg, "factcheck"),
            voice_warning=_voice_warning(run_dir) if before and choice.changed_scenes else None,
        )

    @app.post("/api/runs/{run}/hook/preview", response_model=hook_choice.Preview)
    def hook_preview(run: str, body: ChoiceRequest) -> hook_choice.Preview:
        """Words, estimated duration, rules not met and free warnings of a choice, without writing anything."""
        run_dir = run_path(run)
        try:
            return hook_choice.preview(
                run_dir, _settings_of(run_dir), body.kind, body.entry_id, body.text, body.accepted_edits
            )
        except ValueError as e:
            raise HTTPException(422, str(e)) from e

    @app.post("/api/runs/{run}/hook/reverify", response_model=JobView)
    def hook_reverify(run: str, body: ReverifyRequest) -> Any:
        """Check again the scenes the choice changed (and only them). Paid: 409 + plan until ``confirmed``."""
        run_dir = editable(run)
        cfg = _settings_of(run_dir)
        choice = hook_store.read_choice(run_dir)
        if choice is None or not choice.changed_scenes:
            raise HTTPException(422, "Aucune scène n'a changé avec l'accroche : il n'y a rien à revérifier.")
        own_words = hook_store.reverification(run_dir, choice).status == "own_words"
        plan = plan_scene_check(run_dir, cfg, 0) if own_words else plan_stage(run_dir, cfg, "factcheck")
        if plan.paid and not body.confirmed:
            return needs_confirmation(plan)
        if own_words and plan.paid:
            try:
                with run_lock(run_dir, "hook-verify"):
                    hook_choice.forget_hook_check(run_dir)
            except RunLockedError as e:
                raise HTTPException(409, str(e)) from e
        return start(
            ["resume", str(run_dir), "--until", "factcheck"], "Revérifier les scènes de l'accroche", run, run_dir
        )

    @app.post("/api/runs/{run}/hook/revert", response_model=HookView)
    def hook_revert(run: str) -> HookView:
        """Go back to the script as it was before the choice (free)."""
        run_dir = editable(run)
        cfg = _settings_of(run_dir)
        try:
            with run_lock(run_dir, "hook-revert"):
                hook_choice.revert(run_dir, cfg)
        except RunLockedError as e:
            raise HTTPException(409, str(e)) from e
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        return _view(run_dir, cfg)
