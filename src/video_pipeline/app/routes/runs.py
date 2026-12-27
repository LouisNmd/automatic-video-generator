"""The runs: list, page, files, events, and a new video."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import (
    FileResponse,
    StreamingResponse,
)
from pydantic import BaseModel

from ...core.run_state import (
    STAGES,
    check_angle,
    check_brief,
)
from ...workflow.auto_state import AutoState
from ...workflow.planning import Plan, plan_new_auto, plan_new_video
from ..context import (
    Api,
    output_dir,
    require_workdir,
)
from ..jobs import JobView
from ..run_detail import build_detail, watch_run
from ..run_views import RunDetail
from ..runs import RunSummary, list_runs
from .jobs import checked_duration


class NewVideo(BaseModel):
    topic: str
    #: Duration aimed at [min, max] in seconds (20-90); None = the settings' one.
    duration: list[int] | None = None
    #: Angle or context for the script (optional).
    brief: str = ""
    #: Working name, angle, context and emotion of the video (#438), all optional.
    title: str = ""
    angle: str = ""
    context: str = ""
    emotion: Literal["", "awe", "surprise", "tension"] = ""
    #: « Tout faire d'une traite » (#528): every stage up to the assembled video, after this one confirmation.
    all_in_one: bool = False
    confirmed: bool = False


def running_stage(api: Api, run: str) -> str | None:
    """The validation stage a task of this run is making, from its command line."""
    job = api.ctx.jobs.running_for(run)
    if job is None or not job.command:
        return None
    command = job.command
    if command[0] == "auto" or "--auto" in command:
        state = AutoState.load(api.run_dir(run))
        return state.step if state is not None and state.step in STAGES else None
    if command[0] in ("resume", "generate") and "--until" in command:
        return command[command.index("--until") + 1]
    return {"animate": "clips", "assemble": "assemble"}.get(command[0])


def register(app: FastAPI, api: Api) -> None:
    @app.get("/api/runs", response_model=list[RunSummary])
    def runs() -> list[RunSummary]:
        return list_runs(output_dir())

    @app.get("/api/runs/{run}", response_model=RunDetail)
    def run_detail(run: str) -> RunDetail:
        return build_detail(api.run_dir(run), api.settings(), running_stage(api, run))

    @app.get("/api/runs/{run}/events", include_in_schema=False)
    async def run_events(run: str, request: Request) -> StreamingResponse:
        """Server-sent events: the front reloads the run when a task changes its files."""
        folder = api.run_dir(run)
        stop = asyncio.Event()

        async def stream() -> AsyncIterator[str]:
            try:
                async for message in watch_run(folder, stop):
                    if await request.is_disconnected():
                        break
                    yield message
            finally:
                stop.set()

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})

    @app.get("/api/runs/{run}/files/{path:path}")
    def run_file(run: str, path: str, v: str | None = None) -> FileResponse:
        """A file of the run (images, audio, clips, final video). Range requests are honoured (seeking)."""
        folder = api.run_dir(run)
        target = (folder / path).resolve()
        if not target.is_relative_to(folder.resolve()) or not target.is_file():
            raise HTTPException(404, "Fichier introuvable")
        # A versioned URL changes with the file: it may be cached; an unversioned one never.
        cache = "private, max-age=31536000, immutable" if v else "no-store"
        return FileResponse(target, headers={"Cache-Control": cache})


def register_new(app: FastAPI, api: Api) -> None:
    @app.get("/api/plan/new", response_model=Plan)
    def plan_new() -> Plan:
        return plan_new_video(api.settings())

    @app.post("/api/runs", response_model=JobView)
    def new_video(body: NewVideo) -> Response | JobView:
        topic = body.topic.strip()
        if not topic:
            raise HTTPException(422, "Indiquez un sujet")
        try:
            brief = check_brief(body.brief)
            angle, context = check_angle(body.angle, body.context)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        duration = checked_duration(body.duration)
        require_workdir()
        plan = plan_new_auto(api.settings()) if body.all_in_one else plan_new_video(api.settings())
        if (plan.paid or body.all_in_one) and not body.confirmed:
            return api.needs_confirmation(plan)
        # Only the script, unless all in one was asked: the other stages are validated one by one in the run page.
        args = ["generate", topic, *(["--auto"] if body.all_in_one else ["--until", "script"])]
        if duration is not None and list(duration) != list(api.settings().project.target_duration_seconds):
            args += ["--duration", f"{duration[0]}-{duration[1]}"]
        if brief:
            args += ["--brief", brief]
        extras = (("title", body.title.strip()), ("angle", angle), ("context", context), ("emotion", body.emotion))
        for name, value in extras:
            if value:
                args.append(f"--{name}={value}")
        return api.start(args, f"Nouvelle vidéo : {body.title.strip() or topic}")
