"""The publication kit and the cover."""

from __future__ import annotations

from typing import Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from ...core.run_lock import RunLockedError
from ...engines.publishing.marks import mark_published, unmark_published
from ...engines.publishing.sources import set_wanted
from ...workflow import cover_choice
from ..context import (
    Api,
    answers,
)
from ..jobs import JobView
from ..publication import PublishKit, preview
from ..run_detail import build_detail


class PublishedMark(BaseModel):
    """« Marquer comme publiée »: the optional link of the publication (checked against the platform's domain)."""

    url: str = ""


class SourcesChoice(BaseModel):
    wanted: bool


class CoverChoice(BaseModel):
    """The choices of the thumbnail, all of them (``None`` = automatic, or the text of the titles)."""

    scene: int | None = None
    style: Literal["A", "B", "C"] | None = None
    text: str | None = Field(default=None, max_length=80)
    strong_line: int | None = Field(default=None, ge=-1, le=2)
    outline: bool = True


class CoverResult(BaseModel):
    kit: PublishKit
    #: The task preparing the background, when it was not already made.
    job: JobView | None = None


def register(app: FastAPI, api: Api) -> None:
    @app.get("/api/runs/{run}/publish", response_model=PublishKit)
    def publish_kit(run: str) -> PublishKit:
        """The texts to paste, the page to open and the reminders of each platform, and the cover proposed."""
        run_dir = api.run_dir(run)
        return preview(run_dir, build_detail(run_dir, api.settings()))

    @app.put("/api/runs/{run}/publish/sources", response_model=PublishKit)
    def choose_sources(run: str, body: SourcesChoice) -> PublishKit:
        """« Ajouter les sources » (#503). Free: only the texts to copy change."""
        run_dir = api.run_dir(run)
        try:
            set_wanted(run_dir, body.wanted)
        except RunLockedError as e:
            raise HTTPException(409, str(e)) from e
        return preview(run_dir, build_detail(run_dir, api.settings()))

    @app.post("/api/runs/{run}/published/{platform}", response_model=PublishKit)
    def mark_published_route(
        run: str, platform: Literal["youtube", "tiktok", "instagram"], body: PublishedMark
    ) -> PublishKit:
        """« Marquer comme publiée », with the link of the post when Louis pastes it (checked against the domain)."""
        run_dir = api.run_dir(run)
        shown = preview(run_dir, build_detail(run_dir, api.settings()))
        posted = any(p.platform == platform and p.sources for p in shown.platforms)
        try:
            mark_published(run_dir, platform, body.url, posted)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        except RunLockedError as e:
            raise HTTPException(409, str(e)) from e
        return preview(run_dir, build_detail(run_dir, api.settings()))

    @app.delete("/api/runs/{run}/published/{platform}", response_model=PublishKit)
    def unmark_published_route(run: str, platform: Literal["youtube", "tiktok", "instagram"]) -> PublishKit:
        """« Annuler » : retire la marque (une erreur de clic)."""
        run_dir = api.run_dir(run)
        try:
            unmark_published(run_dir, platform)
        except RunLockedError as e:
            raise HTTPException(409, str(e)) from e
        return preview(run_dir, build_detail(run_dir, api.settings()))

    @app.put("/api/runs/{run}/cover", response_model=CoverResult)
    def make_cover(run: str, body: CoverChoice) -> CoverResult:
        """Save the choices and make ``cover.png``. Free. The background, when it is to be made again, is a task."""
        run_dir = api.editable(run)
        job = None
        with answers():
            ready = cover_choice.save_choices(run_dir, body.model_dump())
        if not ready:
            job = api.start(["thumbnail", str(run_dir)], "Préparer la miniature", run, run_dir)
        return CoverResult(kit=preview(run_dir, build_detail(run_dir, api.settings())), job=job)
