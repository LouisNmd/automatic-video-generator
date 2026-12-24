"""Images of a run: history, drop, restore, characters."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import (
    JSONResponse,
)
from pydantic import BaseModel, Field

from ...core import run_files
from ...core.run_lock import RunLockedError
from ...core.run_state import (
    VISUALS_DIR,
)
from ...engines.images.visuals import history as image_history
from ...workflow import editing
from ...workflow.estimates import (
    estimate_images,
)
from ...workflow.planning import Plan, plan_run
from ...workflow.validation import (
    LABELS,
    VALIDATABLE,
    stage_states,
)
from ..context import (
    Api,
    answers,
)
from ..jobs import JobView


class RedrawCharacter(BaseModel):
    """Redraw a character's reference image (paid: ``confirmed`` after the plan)."""

    confirmed: bool = False


class RestoreImage(BaseModel):
    version: str


class ImageRestored(BaseModel):
    plan: Plan
    #: 0-based scenes that will be redrawn at the next resume (a character's reference changed); empty for a scene.
    redrawn_scenes: list[int] = Field(default_factory=list)


def _megabytes(size: int) -> str:
    """``1,5`` for 1.5 million bytes: one decimal, a French comma (the front shows what the server wrote)."""
    return f"{size / 1_000_000:.1f}".replace(".", ",")


class HistoryCleared(BaseModel):
    """What was deleted for good from the history of the images (#256)."""

    cleared: image_history.Cleared
    usage: image_history.Usage


def register(app: FastAPI, api: Api) -> None:
    @app.get("/api/runs/{run}/images/history", response_model=image_history.Usage)
    def images_history(run: str) -> image_history.Usage:
        """How many old image versions the run keeps and how much room they take (#256). Free; sizes come from here."""
        return image_history.usage(api.run_dir(run) / VISUALS_DIR)

    def _clear_history(run: str, places: list[str] | None, confirmed: bool) -> JSONResponse | HistoryCleared:
        run_dir = api.editable(run)
        visuals = run_dir / VISUALS_DIR
        found = image_history.usage(visuals, places)
        if not confirmed:
            return JSONResponse(
                status_code=409,
                content={
                    "detail": f"{found.versions} anciennes images, {_megabytes(found.bytes)} Mo, seront supprimées "
                    "définitivement. Les images actuelles ne changent pas.",
                    "usage": found.model_dump(),
                },
            )
        try:
            done = image_history.clear(visuals, places)
        except RunLockedError as e:
            raise HTTPException(409, str(e)) from e
        return HistoryCleared(cleared=done, usage=image_history.usage(visuals))

    @app.delete("/api/runs/{run}/images/history", response_model=HistoryCleared)
    def clear_images_history(run: str, confirmed: bool = False) -> JSONResponse | HistoryCleared:
        """Delete every old image version of the run for good (#256); 409 with count and size until ``confirmed``."""
        return _clear_history(run, None, confirmed)

    @app.delete("/api/runs/{run}/images/{kind}/{name}/history", response_model=HistoryCleared)
    def clear_image_history(run: str, kind: str, name: str, confirmed: bool = False) -> JSONResponse | HistoryCleared:
        """Same for one image (a scene or a character): the other images keep their versions."""
        run_dir = api.run_dir(run)
        try:
            stem = editing.image_stem(run_dir, run_files.read_script(run_dir), kind, name)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        return _clear_history(run, [image_history.place_of(run_dir / VISUALS_DIR, stem)], confirmed)

    @app.put("/api/runs/{run}/images/{kind}/{name}", response_model=Plan)
    async def drop_image(run: str, kind: str, name: str, request: Request) -> Plan:
        run_dir = api.editable(run)
        try:
            stem = editing.image_stem(run_dir, run_files.read_script(run_dir), kind, name)
            editing.drop_image(stem, await request.body(), run_dir / VISUALS_DIR)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        return plan_run(run_dir, api.settings(), "resume")

    @app.post("/api/runs/{run}/images/{kind}/{name}/restore", response_model=ImageRestored)
    def restore_image(run: str, kind: str, name: str, body: RestoreImage) -> ImageRestored:
        """Put an older version of an image back (#238). Free, under the run lock; the current image joins the history.

        The image becomes a choice of the person (like one dropped by hand): the next ``resume`` keeps it, even if
        it was made with another prompt. For a character, the shots showing it will be redrawn at the next
        ``resume`` (their reference changed): they are named in ``redrawn_scenes``, nothing is paid here.
        """

        run_dir = api.editable(run)
        raw = run_files.read_script(run_dir)
        with answers():
            editing.restore_image(run_dir, raw, kind, name, body.version)
        shots = [
            i
            for i, scene in enumerate(raw.get("scenes") or [])
            if kind == "cast" and name in ((scene.get("shot") or {}).get("characters") or [])
        ]
        return ImageRestored(plan=plan_run(run_dir, api.settings(), "resume"), redrawn_scenes=shots)


def register_characters(app: FastAPI, api: Api) -> None:
    @app.post("/api/runs/{run}/images/cast/{name}/redraw", response_model=JobView)
    def redraw_character(run: str, name: str, body: RedrawCharacter) -> Response | JobView:
        """Redraw a character's reference image now: a task that draws it again (paid, confirmed).

        The current image is set aside in the history first (never deleted), then ``resume --until cast`` draws
        the missing reference, so the stage page follows the task and shows the drawing in progress. The key frames
        that show the character are not redrawn by this task: the stage « Images » is then to be made again,
        with its own confirmation (the stages are validated one by one).
        """
        run_dir = api.editable(run)
        try:
            stem = editing.image_stem(run_dir, run_files.read_script(run_dir), "cast", name)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        api.busy(run, run_dir)
        settings = api.settings()
        states = {view.stage: view for view in stage_states(run_dir, settings)}
        for earlier in VALIDATABLE[: VALIDATABLE.index("cast")]:
            if states[earlier].status not in ("validated", "skipped"):
                raise HTTPException(409, f"Validez d'abord « {LABELS[earlier]} ».")
        if not body.confirmed:
            return api.needs_confirmation(_redraw_plan(run_dir, name))
        editing.delete_image(stem, run_dir / VISUALS_DIR)
        return api.start(["resume", str(run_dir), "--until", "cast"], f"Redessiner {name}", run, run_dir)

    def _redraw_plan(run_dir: Path, name: str) -> Plan:

        raw = run_files.read_script(run_dir)
        shots = [
            i + 1
            for i, scene in enumerate(raw.get("scenes") or [])
            if name in ((scene.get("shot") or {}).get("characters") or [])
        ]
        plan = Plan(action=f"redessiner {name}")
        plan.add("visuals", f"Personnage {name}", estimate_images(api.settings(), 1), 1)
        if shots:
            cost = estimate_images(api.settings(), len(shots))
            plan.notes.append(
                f"Les images des scènes {', '.join(map(str, shots))} qui le montrent ne sont pas redessinées "
                f"maintenant : relancez ensuite l'étape « Images » (environ {cost.usd_high:.2f} $ de plus), "
                "puis réanimez leurs clips s'il y en a."
            )
        return plan
