"""Reading, rewriting and editing the script."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import FastAPI, HTTPException, Response
from pydantic import BaseModel, Field

from ...core import run_files
from ...core.french_texts import keep_french
from ...core.run_state import (
    REVIEW,
)
from ...core.run_state import settings_of_run as rs_settings
from ...core.script_models import Shot, Staging
from ...engines.script import scene_structure
from ...engines.script.script_review import ReviewRecord, texts_hash
from ...engines.script.script_rewrite import MAX_INSTRUCTIONS, REWRITE, Rewrite, apply_rewrite
from ...workflow import editing, french, silent_voice
from ...workflow.estimates import (
    estimate_plan,
    estimate_proofreading,
    estimate_review,
    estimate_rewrite,
)
from ...workflow.planning import Plan, plan_redraw
from ...workflow.validation import (
    StageState,
    stage_states,
)
from ..context import (
    Api,
    ScriptSaved,
    answers,
)
from ..jobs import JobView


class ReviewRequest(BaseModel):
    """Reads the script as a viewer would (one Claude call). Paid, so confirmed like every paid action."""

    confirmed: bool = False


class RewriteRequest(BaseModel):
    """Ask Claude to rewrite (#299, #360). Paid, so confirmed."""

    confirmed: bool = False
    instructions: str = ""
    #: Also fix the points of the last reading, when there are some.
    include_points: bool = True


class RewriteAccept(BaseModel):
    """Accept the proposal of one scene, with the scenes it goes with."""

    scene: int
    #: « La prononciation ne change pas » : the voice is kept (#302).
    silent_voice: bool = False


class NewScene(BaseModel):
    index: int
    beat: str


class MoveScene(BaseModel):
    direction: scene_structure.Direction


class FrenchRequest(BaseModel):
    #: ``setting``, ``look:<id>``, ``motion:<scene>`` or ``frame:<scene>``.
    fields: list[str] = Field(min_length=1, max_length=20)


class ScenePlanBody(BaseModel):
    shot: Shot
    #: The same two texts typed in French: translated before saving (#466).
    frame_fr: str | None = None
    motion_fr: str | None = None
    staging: Staging | None = None


class Restructured(BaseModel):
    """What a structure change left behind (#300): the stages, and what the person should know."""

    stages: list[StageState]
    warnings: list[str] = Field(default_factory=list)


def register_reading(app: FastAPI, api: Api) -> None:
    @app.post("/api/runs/{run}/script/review", response_model=JobView)
    def review_script(run: str, body: ReviewRequest) -> Response | JobView:
        """Read the script as a viewer who knows nothing: ~0,02 $, nothing is rewritten, no stage is invalidated."""
        run_dir = api.run_dir(run)
        api.busy(run, run_dir)
        settings = api.settings()
        if not settings.review.enabled:
            raise HTTPException(422, "La relecture est désactivée dans les réglages (Relecture du script).")
        try:
            run_files.read_script(run_dir)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        plan = Plan(action="review")
        plan.add("review", "Relecture du script (Claude)", estimate_review(settings), count=1)
        if not body.confirmed:
            return api.needs_confirmation(plan)
        return api.start(["review", str(run_dir)], "Relire le script", run, run_dir)

    @app.post("/api/runs/{run}/script/rewrite", response_model=JobView)
    def rewrite_script(run: str, body: RewriteRequest) -> Response | JobView:
        """Propose a rewrite (#299, #360): the points of the reading, instructions, or both. Nothing is applied."""
        run_dir = api.run_dir(run)
        api.busy(run, run_dir)
        settings = api.settings()
        instructions = body.instructions.strip()
        if len(instructions) > MAX_INSTRUCTIONS:
            raise HTTPException(422, f"La consigne fait plus de {MAX_INSTRUCTIONS} caractères : raccourcissez-la.")
        record = ReviewRecord.load(run_dir / REVIEW)
        try:
            current = record is not None and record.texts_hash == texts_hash(run_files.read_script(run_dir))
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        points = body.include_points and current and record is not None and record.has_findings
        if not points and not instructions:
            raise HTTPException(422, "Rien à réécrire : écrivez une consigne, ou relisez le script.")
        plan = Plan(action="rewrite")
        plan.add("rewrite", "Réécriture du script (Claude)", estimate_rewrite(settings), count=1)
        if not body.confirmed:
            return api.needs_confirmation(plan)
        args = ["review", str(run_dir), "--rewrite", "--yes", f"--instructions={instructions}"]
        if not points:
            args.append("--no-points")
        return api.start(args, "Réécrire le script", run, run_dir)

    @app.post("/api/runs/{run}/script/rewrite/accept", response_model=ScriptSaved)
    def accept_rewrite(run: str, body: RewriteAccept) -> ScriptSaved:
        """Apply a proposed scene and those linked to it, all at once or not at all (#360)."""
        run_dir = api.editable(run)
        settings = rs_settings(run_dir, api.settings())
        proposal = Rewrite.load(run_dir / REWRITE)
        group = proposal.group_of(body.scene) if proposal else []
        if proposal is None or not group:
            raise HTTPException(422, "Aucune proposition pour cette scène.")
        try:
            before = run_files.read_script(run_dir)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        if proposal.outdated(before, group):
            raise HTTPException(
                409, "Le script a changé depuis cette proposition : redemandez la réécriture. Rien n'est enregistré."
            )
        return api.save_edited(run_dir, settings, before, apply_rewrite(before, group), body.silent_voice)

    @app.post("/api/runs/{run}/script/proofread", response_model=JobView)
    def proofread_script(run: str, body: ReviewRequest) -> Response | JobView:
        """Spelling and grammar proposals (#303): nothing is changed and no stage is invalidated."""
        run_dir = api.run_dir(run)
        api.busy(run, run_dir)
        settings = api.settings()
        try:
            run_files.read_script(run_dir)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        plan = Plan(action="proofread")
        plan.add("proofread", "Relecture orthographique (Claude)", estimate_proofreading(settings), count=1)
        if not body.confirmed:
            return api.needs_confirmation(plan)
        return api.start(["proofread", str(run_dir)], "Relire l'orthographe", run, run_dir)


def register_check(app: FastAPI, api: Api) -> None:
    @app.post("/api/runs/{run}/script/redraw-plan", response_model=Plan)
    def redraw_plan_route(run: str, patch: editing.ScriptPatch) -> Plan:
        """What a change not saved yet would have drawn again (the « Ambiance » stage, #407). Free."""
        run_dir = api.run_dir(run)
        try:
            before = run_files.read_script(run_dir)
            raw = editing.apply_patch(before, french.preview_patch(run_dir, before, patch))
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        return plan_redraw(run_dir, rs_settings(run_dir, api.settings()), raw)

    @app.post("/api/runs/{run}/script/check", response_model=editing.ScriptCheck)
    def check_script(run: str, patch: editing.ScriptPatch) -> editing.ScriptCheck:
        run_dir = api.run_dir(run)
        try:
            before = run_files.read_script(run_dir)
            raw = editing.apply_patch(before, french.preview_patch(run_dir, before, patch))
        except ValueError as e:
            return editing.ScriptCheck(valid=False, error=str(e))
        settings = rs_settings(run_dir, api.settings())
        check = editing.check_script(raw, settings)
        if check.valid:
            check.voice = silent_voice.voice_impact(run_dir, settings, before, raw)
        return check


def register_save(app: FastAPI, api: Api) -> None:
    @app.put("/api/runs/{run}/script", response_model=ScriptSaved)
    def save_script(run: str, patch: editing.ScriptPatch) -> ScriptSaved:
        run_dir = api.editable(run)
        settings = rs_settings(run_dir, api.settings())
        pairs: dict[str, str] = {}
        try:
            before = run_files.read_script(run_dir)
            english = patch
            if french.changes(run_dir, before, patch):
                english, pairs = french.translate_patch(run_dir, api.claude_settings(settings), before, patch)
            raw = editing.apply_patch(before, english)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        except RuntimeError as e:
            raise HTTPException(502, str(e)) from e
        saved = api.save_edited(run_dir, settings, before, raw, bool(patch.silent_voice))
        keep_french(run_dir, pairs)  # only once the English is really saved
        return saved

    @app.post("/api/runs/{run}/script/french")
    def script_french(run: str, body: FrenchRequest) -> dict[str, bool]:
        """« Traduire en français » (a video made before): a fraction of a cent, the click is the agreement."""
        run_dir = api.editable(run)
        settings = rs_settings(run_dir, api.settings())
        try:
            french.to_french(run_dir, api.claude_settings(settings), run_files.read_script(run_dir), body.fields)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        except RuntimeError as e:
            raise HTTPException(502, str(e)) from e
        return {"done": True}


def register_structure(app: FastAPI, api: Api) -> None:
    def _restructure(
        run: str, change: Callable[[dict[str, Any]], tuple[dict[str, Any], dict[int, int], list[str]]]
    ) -> Restructured:
        """Adds, removes or moves a scene (#300): the script, then the verdicts that follow their scene."""
        run_dir = api.editable(run)
        settings = rs_settings(run_dir, api.settings())
        with answers():
            warnings = editing.restructure(run_dir, settings, change)
        return Restructured(warnings=warnings, stages=stage_states(run_dir, settings))

    @app.post("/api/runs/{run}/script/scenes", response_model=Restructured)
    def add_scene(run: str, body: NewScene) -> Restructured:
        return _restructure(run, lambda raw: (*scene_structure.insert_scene(raw, body.index, body.beat), []))

    @app.delete("/api/runs/{run}/script/scenes/{index}", response_model=Restructured)
    def remove_scene(run: str, index: int, confirmed: bool = False) -> Restructured:
        if not confirmed:
            raise HTTPException(422, "La suppression d'une scène doit être confirmée.")
        minimum = rs_settings(api.run_dir(run), api.settings()).project.scene_count[0]
        return _restructure(run, lambda raw: scene_structure.delete_scene(raw, index, minimum))

    @app.post("/api/runs/{run}/script/scenes/{index}/move", response_model=Restructured)
    def move_scene(run: str, index: int, body: MoveScene) -> Restructured:
        return _restructure(run, lambda raw: (*scene_structure.move_scene(raw, index, body.direction), []))

    @app.post("/api/runs/{run}/script/scenes/{index}/plan", response_model=JobView)
    def propose_scene_plan(run: str, index: int, body: ReviewRequest) -> Response | JobView:
        """Claude proposes the shot of one scene: paid, nothing is applied."""
        run_dir = api.run_dir(run)
        api.busy(run, run_dir)
        settings = api.settings()
        try:
            scenes = run_files.read_script(run_dir).get("scenes") or []
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        if not 0 <= index < len(scenes):
            raise HTTPException(422, f"Scène {index + 1} inconnue")
        if not str(scenes[index].get("text", "")).strip():
            raise HTTPException(422, f"Écrivez d'abord le texte de la scène {index + 1}, puis enregistrez.")
        plan = Plan(action="plan")
        plan.add("plan", f"Plan de la scène {index + 1} (Claude)", estimate_plan(settings), count=1)
        if not body.confirmed:
            return api.needs_confirmation(plan)
        args = ["regenerate", str(run_dir), "plan", "--scene", str(index)]
        return api.start(args, f"Écrire le plan de la scène {index + 1}", run, run_dir)

    @app.put("/api/runs/{run}/script/scenes/{index}/plan", response_model=Restructured)
    def save_scene_plan(run: str, index: int, body: ScenePlanBody) -> Restructured:
        """Keeps the shot of one scene, proposed or written by hand, while scenes may still change."""

        shot, pairs = body.shot, dict[str, str]()
        if body.frame_fr is not None or body.motion_fr is not None:
            run_dir = api.editable(run)
            patch = editing.ScriptPatch(
                scenes=[
                    editing.ScenePatch(
                        index=index, shot=editing.ShotPatch(frame_fr=body.frame_fr, motion_fr=body.motion_fr)
                    )
                ]
            )
            try:
                # The French is compared with the proposal on screen, not with the scene still empty on disk.
                shown = run_files.read_script(run_dir)
                shown["scenes"][index]["shot"] = body.shot.model_dump(mode="json", exclude_none=True)
                if french.changes(run_dir, shown, patch):
                    english, pairs = french.translate_patch(run_dir, api.claude_settings(api.settings()), shown, patch)
                    written = english.scenes[0].shot
                    assert written is not None
                    shot = body.shot.model_copy(update=written.model_dump(exclude_none=True))
            except (ValueError, LookupError) as e:
                raise HTTPException(422, str(e)) from e
            except RuntimeError as e:
                raise HTTPException(502, str(e)) from e

        def change(raw: dict[str, Any]) -> tuple[dict[str, Any], dict[int, int], list[str]]:
            scenes = raw.get("scenes") or []
            if not 0 <= index < len(scenes):
                raise ValueError(f"Scène {index + 1} inconnue")
            if not shot.frame.strip():
                raise ValueError("Décrivez l'image de départ.")
            scenes[index]["shot"] = shot.model_dump(mode="json", exclude_none=True)
            if body.staging is not None:
                scenes[index]["staging"] = body.staging.model_dump(mode="json", exclude_none=True)
            return raw, {i: i for i in range(len(scenes))}, []

        saved = _restructure(run, change)
        keep_french(api.run_dir(run), pairs)
        return saved

    @app.get("/api/runs/{run}/script/original")
    def original_script(run: str) -> dict[str, Any]:
        original = editing.read_original(api.run_dir(run))
        if original is None:
            raise HTTPException(404, "Pas de version d'origine : le script n'a pas encore été modifié")
        return original
