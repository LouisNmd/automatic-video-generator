"""« Idées d'images » (#434): the reading of the images (409 + plan until confirmed), then accept, keep or go back."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from ...core import run_files
from ...core import run_state as rs
from ...core.config import Settings
from ...core.run_files import load_script
from ...core.run_lock import RunLockedError, run_lock
from ...core.script_models import Script
from ...engines.images.image_texts import keep_french
from ...engines.images.layers.generator import LAYERS_DIR, LayerGenerator
from ...engines.images.shot_review import SceneReview, ShotReview, exclusions, plan_fingerprint
from ...workflow import editing
from ...workflow.estimates import estimate_images, estimate_shot_review
from ...workflow.planning import Plan, plan_redraw
from ..jobs import JobView


class ShotCard(BaseModel):
    index: int
    text: str
    idea: str
    strong: bool
    reason: str
    before_fr: str
    after_fr: str
    refused: str
    #: ``pending``, ``accepted`` or ``kept``.
    status: str
    #: A new plan is there and can be accepted.
    ready: bool
    #: The text or the plan changed since the proposal.
    outdated: bool
    #: Accepted, and the previous plan can still be put back.
    revertible: bool


class ShotsView(BaseModel):
    #: What a reading costs (dollars), shown beside the button.
    usd_low: float
    usd_high: float
    total: int = 0
    scenes: list[ShotCard] = []
    #: Scenes left alone, with why (French), by scene number (1-based).
    excluded: dict[str, str] = {}
    #: Drawings already made that the script would now have drawn again. Nothing is launched.
    redraw_count: int = 0
    redraw_usd: float = 0.0


class SearchRequest(BaseModel):
    confirmed: bool = False


class AcceptRequest(BaseModel):
    #: None = every proposal still waiting.
    scenes: list[int] | None = None


def _redraw(run_dir: Path, settings: Settings, raw: dict[str, Any]) -> tuple[int, float]:
    """Key frames and 2D drawings already made that are now out of date, and their cost."""
    visuals = run_dir / rs.VISUALS_DIR
    plan = plan_redraw(run_dir, settings, raw)
    count = sum(item.count or 0 for item in plan.items)
    try:
        layers = LayerGenerator(settings)
        specs, _, _ = layers.specs(raw, None, visuals)
        files = {spec.id: spec.file for spec in specs}
        made = [i for i in layers.plan(raw, visuals).new if (visuals / LAYERS_DIR / files.get(i, "-")).is_file()]
    except ValueError:
        made = []
    usd = plan.usd_high + estimate_images(settings, len(made)).usd_high
    return count + len(made), round(usd, 3)


def register(
    app: FastAPI,
    run_path: Callable[[str], Path],
    editable: Callable[[str], Path],
    settings: Callable[[], Settings],
    start: Callable[..., JobView],
    needs_confirmation: Callable[[Plan], Any],
    save_script: Callable[..., Any],
) -> None:
    def read(run_dir: Path) -> tuple[dict[str, Any], Script]:
        try:
            raw = run_files.read_script(run_dir)
            return raw, load_script(raw)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e

    def view(run_dir: Path) -> ShotsView:
        cfg = rs.settings_of_run(run_dir, settings())
        raw, script = read(run_dir)
        estimate = estimate_shot_review(cfg, len(script.scenes))
        cards: list[ShotCard] = []
        review = ShotReview.load(run_dir)
        for record in review.scenes:
            if record.index >= len(script.scenes):
                continue
            now = plan_fingerprint(script, record.index)
            pending = record.status == "pending" and record.shot is not None
            cards.append(
                ShotCard(
                    **record.model_dump(
                        include={"index", "idea", "strong", "reason", "before_fr", "after_fr", "refused", "status"}
                    ),
                    text=script.scenes[record.index].text,
                    ready=pending and record.fingerprint == now,
                    outdated=pending and record.fingerprint != now,
                    revertible=record.status == "accepted" and record.applied == now,
                )
            )
        count, usd = _redraw(run_dir, cfg, raw) if any(c.status == "accepted" for c in cards) else (0, 0.0)
        return ShotsView(
            usd_low=estimate.usd_low,
            usd_high=estimate.usd_high,
            total=len(script.scenes),
            scenes=cards,
            excluded={str(i + 1): why for i, why in exclusions(run_dir, script).items()},
            redraw_count=count,
            redraw_usd=usd,
        )

    @app.get("/api/runs/{run}/shots", response_model=ShotsView)
    def get_shots(run: str) -> ShotsView:
        return view(run_path(run))

    @app.post("/api/runs/{run}/shots/review", response_model=JobView)
    def review_shots(run: str, body: SearchRequest) -> Any:
        run_dir = editable(run)
        cfg = rs.settings_of_run(run_dir, settings())
        _, script = read(run_dir)
        plan = Plan(action="shots")
        plan.add("shots", "Relire les images (Claude)", estimate_shot_review(cfg, len(script.scenes)), count=1)
        if not body.confirmed:
            return needs_confirmation(plan)
        return start(["shots", str(run_dir)], "Relire les images", run, run_dir)

    def write(run_dir: Path, patches: list[editing.ScenePatch], before: dict[str, Any], clear: list[int]) -> None:
        """One write, the same way as the editor. ``clear``: scenes that had no staging (going back)."""
        cfg = rs.settings_of_run(run_dir, settings())
        try:
            raw = editing.apply_patch(before, editing.ScriptPatch(scenes=patches))
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        for index in clear:
            raw["scenes"][index].pop("staging", None)
        save_script(run_dir, cfg, before, raw, plans_only=True)

    def patch_of(index: int, shot: dict[str, Any], staging: dict[str, Any] | None) -> editing.ScenePatch:
        fields = {k: v for k, v in shot.items() if k in editing.ShotPatch.model_fields}
        return editing.ScenePatch.model_validate({"index": index, "shot": fields, "staging": staging})

    @app.post("/api/runs/{run}/shots/accept", response_model=ShotsView)
    def accept(run: str, body: AcceptRequest) -> ShotsView:
        """Free. Nothing is drawn: the drawings of the changed scenes are then out of date."""
        run_dir = editable(run)
        try:
            with run_lock(run_dir, "shots"):
                before, script = read(run_dir)
                review = ShotReview.load(run_dir)
                excluded = exclusions(run_dir, script)
                chosen: list[SceneReview] = []
                for record in review.scenes:
                    if record.status != "pending" or record.shot is None or record.index >= len(script.scenes):
                        continue
                    if body.scenes is not None and record.index not in body.scenes:
                        continue
                    if record.index in excluded or record.fingerprint != plan_fingerprint(script, record.index):
                        continue
                    chosen.append(record)
                if not chosen or (body.scenes is not None and len(chosen) < len(set(body.scenes))):
                    raise HTTPException(
                        409, "La scène a changé depuis cette proposition : relisez les images. Rien n'est enregistré."
                    )
                patches = [patch_of(r.index, r.shot or {}, r.staging) for r in chosen]
                previous = {
                    r.index: {
                        "shot": script.scenes[r.index].shot.model_dump(mode="json", exclude_none=True),
                        "staging": before["scenes"][r.index].get("staging"),
                    }
                    for r in chosen
                }
                write(run_dir, patches, before, [])
                _, after = read(run_dir)
                for record in chosen:
                    record.status, record.previous = "accepted", previous[record.index]
                    record.applied = plan_fingerprint(after, record.index)
                    keep_french(run_dir, {after.scenes[record.index].shot.frame: record.after_fr})
                review.save(run_dir)
        except RunLockedError as e:
            raise HTTPException(409, str(e)) from e
        return view(run_dir)

    def one(review: ShotReview, index: int) -> SceneReview:
        record = review.of(index)
        if record is None:
            raise HTTPException(422, "Aucune proposition pour cette scène.")
        return record

    @app.post("/api/runs/{run}/shots/{index}/keep", response_model=ShotsView)
    def keep(run: str, index: int) -> ShotsView:
        run_dir = editable(run)
        review = ShotReview.load(run_dir)
        record = one(review, index)
        if record.status == "pending":
            record.status = "kept"
            review.save(run_dir)
        return view(run_dir)

    @app.post("/api/runs/{run}/shots/{index}/revert", response_model=ShotsView)
    def revert(run: str, index: int) -> ShotsView:
        """The plan of before the acceptance, scene by scene."""
        run_dir = editable(run)
        try:
            with run_lock(run_dir, "shots"):
                before, script = read(run_dir)
                review = ShotReview.load(run_dir)
                record = one(review, index)
                if (
                    record.status != "accepted"
                    or record.previous is None
                    or index >= len(script.scenes)
                    or record.applied != plan_fingerprint(script, index)
                ):
                    raise HTTPException(409, "La scène a changé depuis : l'ancien plan n'est plus remis.")
                staging = record.previous.get("staging")
                write(run_dir, [patch_of(index, record.previous["shot"], staging)], before, [] if staging else [index])
                _, after = read(run_dir)
                record.status, record.fingerprint = "pending", plan_fingerprint(after, index)
                record.previous, record.applied = None, ""
                review.save(run_dir)
        except RunLockedError as e:
            raise HTTPException(409, str(e)) from e
        return view(run_dir)
