"""The 2D engine in the app (#181): per-scene mode, plan type, effects, marks, drawings.

The front shows, the server computes. Nothing here draws or pays by itself: what costs money answers 409 with its
plan until the request says ``confirmed``. Every write takes ``run.lock`` and is atomic; a mark placed by the user
(``source: click``) is never overwritten by a calculation, only by « Recalculer »; coordinates are relative to the
drawing and checked (0 to 1). Nothing is served outside the run folder.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from ...core import run_state as rs
from ...core.beam_place import BeamPlacement
from ...core.config import Settings
from ...engines.images.layers.generator import LAYERS_DIR, LayerGenerator
from ...engines.images.layers.refusals import RecheckResult, RefusalReport
from ...engines.images.layers.refusals import report as refusal_report
from ...workflow import engine2d_actions
from ...workflow.planning import Plan, plan_layers
from ..context import answers
from ..engine2d_views import (
    Engine2DView,
    LayersSummary,
    LayerView,
    build_view,
    draw_all,
    layer_view,
)
from ..jobs import JobView


class UseComposed(BaseModel):
    confirmed: bool = False


class EngineChoice(BaseModel):
    """What to change. A key left out is unchanged; ``null`` goes back to the engine's own choice."""

    mode: Literal["2d", "clip", "still"] | None = None
    recipe: str | None = None
    #: The ticked effects (#381): ``null`` = the engine's own, an empty list = none. Unknown ids are ignored.
    effects: list[str] | None = None
    #: 25 to 175 percent by steps of 25; ``null`` or 100 = the engine's own.
    intensity: int | None = None
    confirmed: bool = False


class EngineResult(BaseModel):
    view: Engine2DView
    #: Kept for older callers: no task starts from this route any more (#272).
    job: JobView | None = None


class MarkMove(BaseModel):
    layer: str
    name: str
    x: float
    y: float
    #: Only for the zones of a whole picture (#290); None keeps the size it had.
    radius: float | None = None


class LayerRef(BaseModel):
    layer: str


class RedrawRequest(BaseModel):
    layers: list[str] = Field(min_length=1)
    confirmed: bool = False


class DrawRequest(BaseModel):
    #: ``None`` (the « tout dessiner » button): the scenes that are in 2D engine mode (#216), found by the server.
    scenes: list[int] | None = None
    confirmed: bool = False
    #: « Lancer l'animation 2D » (#272): draw what is missing, compose, then render the preview of each scene, in one
    #: task. Nothing to draw: the preview only (free, no confirmation).
    then_preview: bool = False


class KeepResponse(BaseModel):
    layer: LayerView
    #: What to know before trusting the drawing: marks not computed, legs not separable.
    warnings: list[str] = Field(default_factory=list)


def _settings_of(settings: Callable[[], Settings], run_dir: Path) -> Settings:
    return rs.settings_of_run(run_dir, settings())


def register(
    app: FastAPI,
    run_path: Callable[[str], Path],
    editable: Callable[[str], Path],
    settings: Callable[[], Settings],
    start: Callable[..., JobView],
    needs_confirmation: Callable[[Plan], Any],
) -> None:
    """Add the 2D engine routes (``run_path`` reads, ``editable`` also refuses a busy run)."""
    _register_scene(app, run_path, editable, settings, start, needs_confirmation)
    _register_marks(app, run_path, editable, settings, start, needs_confirmation)
    _register_drawings(app, run_path, editable, settings, start, needs_confirmation)


def _register_scene(
    app: FastAPI,
    run_path: Callable[[str], Path],
    editable: Callable[[str], Path],
    settings: Callable[[], Settings],
    start: Callable[..., JobView],
    needs_confirmation: Callable[[Plan], Any],
) -> None:
    @app.get("/api/runs/{run}/scenes/{index}/engine2d", response_model=Engine2DView)
    def engine_view(run: str, index: int) -> Engine2DView:
        run_dir = run_path(run)
        return build_view(run_dir, _settings_of(settings, run_dir), index)

    @app.post("/api/runs/{run}/scenes/{index}/engine2d/use-composed", response_model=EngineResult)
    def use_composed(run: str, index: int, body: UseComposed) -> Any:
        """Replace the image kept by hand with the composed one. Free, but the user's file is moved: it needs
        ``confirmed``. The old file goes to ``visuals/_remplacées/``, never deleted."""
        run_dir = editable(run)
        cfg = _settings_of(settings, run_dir)
        with answers():
            engine2d_actions.use_composed(run_dir, cfg, index, body.confirmed)
        return EngineResult(view=build_view(run_dir, cfg, index), job=None)

    @app.put("/api/runs/{run}/scenes/{index}/engine2d", response_model=EngineResult)
    def engine_set(run: str, index: int, body: EngineChoice) -> Any:
        """Change the mode, the plan type or the effects of a scene. Always free (#272): a new plan type only
        saves the choice, the drawings it needs are drawn (paid, confirmed) by « Lancer l'animation 2D »."""
        run_dir = editable(run)
        cfg = _settings_of(settings, run_dir)
        with answers():
            engine2d_actions.choose_engine(
                run_dir, cfg, index, body.model_fields_set, body.mode, body.recipe, body.effects, body.intensity
            )
        return EngineResult(view=build_view(run_dir, cfg, index))

    def _scene_drawn(run: str, index: int, placement: BeamPlacement | None) -> EngineResult:
        run_dir = editable(run)
        with answers():
            engine2d_actions.place_beam(run_dir, index, placement)
        return EngineResult(view=build_view(run_dir, _settings_of(settings, run_dir), index))

    @app.put("/api/runs/{run}/scenes/{index}/engine2d/beam", response_model=EngineResult)
    def beam_set(run: str, index: int, body: BeamPlacement) -> Any:
        """Place the beam of light by hand (#401). Free."""
        return _scene_drawn(run, index, body)

    @app.delete("/api/runs/{run}/scenes/{index}/engine2d/beam", response_model=EngineResult)
    def beam_reset(run: str, index: int) -> Any:
        """Go back to the detection."""
        return _scene_drawn(run, index, None)


def _register_marks(
    app: FastAPI,
    run_path: Callable[[str], Path],
    editable: Callable[[str], Path],
    settings: Callable[[], Settings],
    start: Callable[..., JobView],
    needs_confirmation: Callable[[Plan], Any],
) -> None:
    @app.put("/api/runs/{run}/layers/marks", response_model=None)
    def mark_set(run: str, body: MarkMove) -> None:
        run_dir = editable(run)
        with answers():
            engine2d_actions.move_mark(run_dir, body.layer, body.name, body.x, body.y, body.radius)

    @app.post("/api/runs/{run}/layers/marks/recalculate", response_model=None)
    def marks_recalculate(run: str, body: LayerRef) -> None:
        run_dir = editable(run)
        with answers():
            engine2d_actions.recalculate_marks(run_dir, _settings_of(settings, run_dir), body.layer)

    @app.put("/api/runs/{run}/layers/keep", response_model=KeepResponse)
    def layer_keep(run: str, body: LayerRef) -> KeepResponse:
        """Keep a refused drawing as it is (free, no ``confirmed``): the check is an opinion, not a lock (#257)."""
        run_dir = editable(run)
        with answers():
            warnings = engine2d_actions.keep_layer(run_dir, _settings_of(settings, run_dir), body.layer)
        view = layer_view(run_dir, body.layer, LayerGenerator.load_index(run_dir / rs.VISUALS_DIR).layers)
        return KeepResponse(layer=view, warnings=warnings)

    @app.post("/api/runs/{run}/layers/recheck", response_model=RecheckResult)
    def layers_recheck(run: str) -> RecheckResult:
        """Check the refused drawings again with the current rules, on the files already there (free, no call)."""
        run_dir = editable(run)
        with answers():
            return engine2d_actions.recheck_layers(run_dir, _settings_of(settings, run_dir))

    @app.get("/api/runs/{run}/layers/refusals", response_model=RefusalReport)
    def layers_refusals(run: str) -> RefusalReport:
        """The refusals of the run by kind of drawing and by code, with the measured values (free)."""
        return refusal_report(run_path(run) / rs.VISUALS_DIR / LAYERS_DIR)


def _register_drawings(
    app: FastAPI,
    run_path: Callable[[str], Path],
    editable: Callable[[str], Path],
    settings: Callable[[], Settings],
    start: Callable[..., JobView],
    needs_confirmation: Callable[[Plan], Any],
) -> None:
    @app.get("/api/runs/{run}/layers", response_model=list[LayerView])
    def layers_list(run: str) -> list[LayerView]:
        run_dir = run_path(run)
        visuals = run_dir / rs.VISUALS_DIR
        found = LayerGenerator.load_index(visuals)
        return [layer_view(run_dir, i, found.layers) for i in sorted(found.layers)]

    @app.post("/api/runs/{run}/layers/draw", response_model=JobView)
    def layers_draw(run: str, body: DrawRequest) -> Any:
        """Draw the missing drawings (paid, 409 with the plan until confirmed), then compose the stills."""
        run_dir = editable(run)
        cfg = _settings_of(settings, run_dir)
        try:
            if body.scenes is None:
                scenes, plan, _ = draw_all(run_dir, cfg, None)
                if not scenes:
                    raise HTTPException(
                        422,
                        "Aucune scène n'est en moteur 2D : choisissez le mode « Moteur 2D » d'au moins une scène "
                        "(fiche de la scène) avant de dessiner les calques.",
                    )
            else:
                scenes = body.scenes
                plan = plan_layers(run_dir, cfg, scenes)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        if plan.paid and not body.confirmed:
            return needs_confirmation(plan)
        args = ["layers", str(run_dir)]
        for i in scenes:
            args += ["--scene", str(i)]
        if body.then_preview:
            args.append("--then-preview")
            return start(args, "Animation 2D", run, run_dir)
        return start(args, "Dessins en calques", run, run_dir)

    @app.get("/api/runs/{run}/layers/summary", response_model=LayersSummary)
    def layers_summary(run: str) -> LayersSummary:
        """What the « Dessiner tous les calques manquants » button would do and cost. Free, no network."""
        run_dir = run_path(run)
        try:
            return draw_all(run_dir, _settings_of(settings, run_dir), None)[2]
        except ValueError as e:
            raise HTTPException(422, str(e)) from e

    @app.post("/api/runs/{run}/layers/redraw", response_model=JobView)
    def layers_redraw(run: str, body: RedrawRequest) -> Any:
        """Draw again one or more drawings. A drawing used by other scenes
        says so in the plan. Paid: 409 with the plan until confirmed."""
        run_dir = editable(run)
        cfg = _settings_of(settings, run_dir)
        found = LayerGenerator.load_index(run_dir / rs.VISUALS_DIR)
        ids: list[str] = []
        for layer in body.layers:
            if layer not in found.layers:
                raise HTTPException(422, f"Dessin inconnu : {layer}")
            if layer not in ids:
                ids.append(layer)
        scenes = sorted({s for each in ids for s in found.layers[each].scenes})
        try:
            plan = plan_layers(run_dir, cfg, scenes, ids)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        for each in ids:
            others = [s + 1 for s in found.layers[each].scenes]
            if len(others) > 1:
                plan.notes.append(f"{each} est utilisé par les scènes {', '.join(str(n) for n in others)}.")
        if plan.paid and not body.confirmed:
            return needs_confirmation(plan)
        args = ["layers", str(run_dir)]
        for i in scenes:
            args += ["--scene", str(i)]
        for each in ids:
            args += ["--redraw", each]
        return start(args, "Redessiner des calques", run, run_dir)

    @app.put("/api/runs/{run}/layers/image", response_model=LayerView)
    async def layer_drop(run: str, layer: str, request: Request) -> LayerView:
        """Drop an image in place of a drawing (free): it is kept as the user's and its marks are computed again."""
        run_dir = editable(run)
        data = await request.body()
        with answers():
            engine2d_actions.drop_layer(run_dir, _settings_of(settings, run_dir), layer, data)
        found = LayerGenerator.load_index(run_dir / rs.VISUALS_DIR)
        return layer_view(run_dir, layer, found.layers)
