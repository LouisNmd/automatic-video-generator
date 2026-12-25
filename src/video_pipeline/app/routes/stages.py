"""Validating and launching the stages."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from ...core.run_lock import RunLockedError
from ...core.run_state import (
    CLIPS_DIR,
)
from ...engines.clips.generator import ClipGenerator
from ...workflow.planning import plan_stage
from ...workflow.readiness import readiness, scene_names
from ...workflow.scene_validation import PARTS, ScenePartState, scene_states
from ...workflow.stage_gestures import (
    scene_part_click,
    start_without_clip_if_none,
    validate_scene_click,
    validate_stage_click,
)
from ...workflow.validation import (
    LABELS,
    MANUAL_START,
    VALIDATABLE,
    StageState,
    blocker,
    job_args,
    next_stage,
    screen_label,
    stage_states,
)
from ..context import (
    Api,
)
from ..jobs import JobView
from .clips import check_clip_key


class StageValidate(BaseModel):
    """Validate a stage. ``continue`` also starts the next stage (paid ones need ``confirmed`` first).

    The app never sends ``continue`` any more (#292): « Valider » starts nothing, « Lancer » is a separate action.
    The field stays for agents and tests, with the same behaviour.
    """

    model_config = ConfigDict(populate_by_name=True)

    continue_: bool = Field(default=False, alias="continue")
    #: Keep the text although the fact-check found false claims (the person confirms it is right).
    accept_factcheck: bool = False
    #: Animation model when the next stage is the animation.
    model: str | None = None
    confirmed: bool = False


class StageRun(BaseModel):
    """Make (or make again) one stage. Paid ones need ``confirmed``."""

    model: str | None = None
    confirmed: bool = False


class SceneStatesResult(BaseModel):
    """The parts of every scene after a validation or a reopening, and the stages they feed."""

    scenes: list[dict[str, ScenePartState]]
    stages: list[StageState]


class SceneValidated(SceneStatesResult):
    """The answer of the one-gesture validation of a scene: the states and the scene to open next."""

    #: The next scene to validate (0-based): the first after this one, else the first left, else None.
    next_scene: int | None = None


class StageResult(BaseModel):
    stages: list[StageState]
    #: The task started for the next stage, if any.
    job: JobView | None = None


def _stage_args(stage: str, run_dir: Path, model: str | None) -> list[str]:
    args = job_args(stage, run_dir)
    if args is None:
        raise HTTPException(422, f"« {LABELS[stage]} » ne se lance pas ici.")
    if stage == "clips" and model:
        args += ["--model", model]
    return args


def _scene_part(api: Api, run: str, index: int, part: str, reopen: bool) -> SceneStatesResult:
    run_dir = api.run_dir(run)
    if part not in PARTS:
        raise HTTPException(422, f"Partie inconnue : {part} (image, animation ou montage).")
    api.busy(run, run_dir)
    settings = api.settings()
    count = len(scene_states(run_dir, settings))
    if not 0 <= index < count:
        raise HTTPException(422, f"Scène inconnue : {index + 1} (la vidéo en a {count}).")
    try:
        states, stages = scene_part_click(run_dir, settings, index, part, reopen)
    except (ValueError, RunLockedError) as e:
        raise HTTPException(409, str(e)) from e
    return SceneStatesResult(scenes=states, stages=stages)


def register(app: FastAPI, api: Api) -> None:
    _register_validation(app, api)
    _register_run(app, api)


def _register_validation(app: FastAPI, api: Api) -> None:
    @app.post("/api/runs/{run}/stages/{stage}/validate", response_model=StageResult)
    def validate_stage_route(run: str, stage: str, body: StageValidate) -> Response | StageResult:
        """Validate ``stage``; with ``continue``, start the next stage (after its confirmation, if paid).

        A paid next stage is refused with its plan (409) before anything is validated, so a refusal never
        leaves a half-done step.
        """
        run_dir = api.run_dir(run)
        if stage not in VALIDATABLE:
            raise HTTPException(422, f"Étape inconnue ou sans validation : {stage}")
        api.busy(run, run_dir)
        settings = api.settings()
        following = next_stage(stage) if body.continue_ else None
        while following is not None and any(
            v.stage == following and v.status == "skipped" for v in stage_states(run_dir, settings)
        ):
            following = next_stage(following)  # a stage that does not apply (e.g. « Accroche » off) is passed
        if following in MANUAL_START:
            following = None  # never started from here: the stage needs choices before it can be paid
        if following is not None and job_args(following, run_dir) is not None:
            if following == "clips":
                check_clip_key(settings, body.model)
            try:
                plan = plan_stage(run_dir, settings, following, body.model)
            except ValueError as e:
                raise HTTPException(422, str(e)) from e
            if plan.paid and not body.confirmed:
                return api.needs_confirmation(plan)
        try:
            states = validate_stage_click(run_dir, settings, stage, body.accept_factcheck)
        except (ValueError, RunLockedError) as e:
            raise HTTPException(409, str(e)) from e
        job = None
        if following is not None and job_args(following, run_dir) is not None:
            job = api.start(
                _stage_args(following, run_dir, body.model),
                f"Lancer : {screen_label(following)}",
                run,
                run_dir,
            )
        return StageResult(stages=states, job=job)

    @app.post("/api/runs/{run}/scenes/{index}/validate", response_model=SceneValidated)
    def validate_scene_route(run: str, index: int) -> SceneValidated:
        """Validate every part of one scene at once (free, all or nothing, one run lock)."""
        run_dir = api.run_dir(run)
        api.busy(run, run_dir)
        settings = api.settings()
        before = scene_states(run_dir, settings)
        if not 0 <= index < len(before):
            raise HTTPException(422, f"Scène inconnue : {index + 1} (la vidéo en a {len(before)}).")
        try:
            states, next_scene, stages = validate_scene_click(run_dir, settings, index)
        except (ValueError, RunLockedError) as e:
            raise HTTPException(409, str(e)) from e
        return SceneValidated(scenes=states, stages=stages, next_scene=next_scene)

    @app.post("/api/runs/{run}/scenes/{index}/{part}/validate", response_model=SceneStatesResult)
    def validate_scene_part_route(run: str, index: int, part: str) -> SceneStatesResult:
        """Validate the image, the animation or the montage of one scene (free)."""
        return _scene_part(api, run, index, part, reopen=False)

    @app.post("/api/runs/{run}/scenes/{index}/{part}/reopen", response_model=SceneStatesResult)
    def reopen_scene_part_route(run: str, index: int, part: str) -> SceneStatesResult:
        """Forget the validation of one part of a scene (free): no file and no other part changes."""
        return _scene_part(api, run, index, part, reopen=True)


def _register_run(app: FastAPI, api: Api) -> None:
    @app.post("/api/runs/{run}/stages/{stage}/run", response_model=JobView)
    def run_stage(run: str, stage: str, body: StageRun) -> Response | JobView:
        """Make (or make again) ``stage``, once every earlier stage is validated. Paid ones need ``confirmed``."""
        run_dir = api.run_dir(run)
        if stage not in VALIDATABLE:
            raise HTTPException(422, f"Étape inconnue ou sans lancement : {stage}")
        api.busy(run, run_dir)
        settings = api.settings()
        why = blocker(stage_states(run_dir, settings), stage)
        if why:
            raise HTTPException(409, why)
        if stage == "assemble":
            missing = readiness(run_dir, settings).missing_images
            if missing:
                raise HTTPException(409, f"Il manque l'image de {scene_names(missing)} : dessinez avant d'assembler.")
        if stage in ("keyframes", "assemble"):
            start_without_clip_if_none(run_dir)
        if stage == "clips":
            if ClipGenerator.selection(run_dir / CLIPS_DIR) == []:
                raise HTTPException(
                    422, "Aucune scène à animer : cochez au moins une scène, ou validez l'étape sans animation."
                )
            check_clip_key(settings, body.model)
        try:
            plan = plan_stage(run_dir, settings, stage, body.model)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        if plan.paid and not body.confirmed:
            return api.needs_confirmation(plan)
        return api.start(_stage_args(stage, run_dir, body.model), f"Lancer : {screen_label(stage)}", run, run_dir)
