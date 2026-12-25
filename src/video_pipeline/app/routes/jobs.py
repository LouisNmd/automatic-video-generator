"""What a run would redo, and the tasks of the worker."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import (
    StreamingResponse,
)
from pydantic import BaseModel

from ...core.config import check_duration
from ...workflow.planning import Plan, plan_run, plan_stage
from ..context import (
    Api,
)
from ..jobs import JobView
from .clips import check_clip_key


class RunAction(BaseModel):
    """A task on a run. Paid actions need ``confirmed`` (the front shows the plan and its cost first)."""

    action: Literal["resume", "regenerate", "animate", "assemble"]
    step: Literal["script", "factcheck", "voice", "visuals", "captions", "clips"] | None = None
    scenes: list[int] | None = None
    accept_factcheck: bool = False
    #: New duration [min, max] of a rewritten script (step script only); kept in the video's manifest.
    duration: list[int] | None = None
    #: Animation model of the clips (``clip_models``); None = the default one. Only for animate and clips.
    model: str | None = None
    confirmed: bool = False


STEP_LABELS = {
    "script": "Nouveau script",
    "factcheck": "Revérifier les faits",
    "voice": "Refaire la voix",
    "visuals": "Refaire les images",
    "captions": "Refaire les sous-titres",
    "clips": "Refaire les clips",
}


def action_label(body: RunAction) -> str:
    if body.action == "regenerate":
        label = STEP_LABELS[body.step or "visuals"]
        if body.scenes:
            label += f" (scène{'s' if len(body.scenes) > 1 else ''} {', '.join(map(str, sorted(body.scenes)))})"
        return label
    label = {"resume": "Reprendre", "animate": "Animer", "assemble": "Assembler"}[body.action]
    return label + (" en maintenant le texte" if body.accept_factcheck else "")


def checked_duration(duration: list[int] | None) -> tuple[int, int] | None:
    """A duration of the request, checked with the bounds of the engine (422 with its French message)."""
    if duration is None:
        return None
    if len(duration) != 2:
        raise HTTPException(422, "La durée visée se donne en deux nombres : minimum et maximum, en secondes.")
    try:
        return check_duration(duration[0], duration[1])
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


def action_args(body: RunAction, run_dir: Path) -> list[str]:
    if body.model and not (body.action == "animate" or (body.action == "regenerate" and body.step == "clips")):
        raise HTTPException(422, "Le modèle d'animation ne s'applique qu'aux clips")
    duration = checked_duration(body.duration)
    if duration is not None and not (body.action == "regenerate" and body.step == "script"):
        raise HTTPException(422, "Une durée ne s'applique qu'à un nouveau script")
    if body.action == "regenerate":
        if body.step is None:
            raise HTTPException(422, "Indiquez l'étape à refaire")
        if body.step == "script" and body.scenes:
            raise HTTPException(422, "Le script est toujours refait en entier")
        args = ["regenerate", str(run_dir), body.step]
        if duration is not None:
            args += ["--duration", f"{duration[0]}-{duration[1]}"]
        for scene in sorted(set(body.scenes or [])):
            args += ["--scene", str(scene)]
        return args + (["--model", body.model] if body.model else [])
    args = [body.action, str(run_dir)]
    args += ["--accept-factcheck"] if body.accept_factcheck else []
    args += ["--existing"] if body.action == "assemble" else []
    return args + (["--model", body.model] if body.model and body.action == "animate" else [])


def register_run(app: FastAPI, api: Api) -> None:
    @app.get("/api/runs/{run}/plan", response_model=Plan)
    def run_plan(
        run: str,
        action: Literal["resume", "regenerate", "animate", "assemble"] = "resume",
        step: str | None = None,
        scenes: str | None = None,
        model: str | None = None,
        stage: str | None = None,
    ) -> Plan:
        if stage is not None:
            # The cost of one validation stage (« Valider et continuer »), not of the whole run.
            try:
                return plan_stage(api.run_dir(run), api.settings(), stage, model)
            except ValueError as e:
                raise HTTPException(422, str(e)) from e
        chosen = [int(n) for n in scenes.split(",") if n.strip().isdigit()] if scenes else None
        try:
            return plan_run(api.run_dir(run), api.settings(), action, step, chosen, model)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e

    @app.post("/api/runs/{run}/jobs", response_model=JobView)
    def run_job(run: str, body: RunAction) -> Response | JobView:
        run_dir = api.run_dir(run)
        api.busy(run, run_dir)
        settings = api.settings()
        duration = checked_duration(body.duration)
        try:
            plan = plan_run(run_dir, settings, body.action, body.step, body.scenes, body.model, duration)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        if any(item.step == "clips" for item in plan.items):
            check_clip_key(settings, body.model)
        if (plan.paid or body.accept_factcheck) and not body.confirmed:
            return api.needs_confirmation(plan)
        return api.start(action_args(body, run_dir), action_label(body), run, run_dir)


def register_tasks(app: FastAPI, api: Api) -> None:
    @app.get("/api/jobs", response_model=list[JobView])
    def jobs(run: str | None = None) -> list[JobView]:
        return [job.view(events=False) for job in api.ctx.jobs.all() if run is None or job.run == run]

    @app.get("/api/jobs/{job_id}", response_model=JobView)
    def job(job_id: str) -> JobView:
        found = api.ctx.jobs.get(job_id)
        if found is None:
            raise HTTPException(404, "Tâche introuvable")
        return found.view()

    @app.post("/api/jobs/{job_id}/stop", response_model=JobView)
    def stop_job(job_id: str) -> JobView:
        if api.ctx.jobs.get(job_id) is None:
            raise HTTPException(404, "Tâche introuvable")
        return api.ctx.jobs.stop(job_id).view(events=False)

    @app.get("/api/jobs/{job_id}/events", include_in_schema=False)
    async def job_events(job_id: str, request: Request, start: int = 0) -> StreamingResponse:
        """Server-sent events of a task: past events first, then the new ones, until it ends."""
        found = api.ctx.jobs.get(job_id)
        if found is None:
            raise HTTPException(404, "Tâche introuvable")

        async def stream() -> AsyncIterator[str]:
            sent = start
            while True:
                events = list(found.events)
                for event in events[sent:]:
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                sent = max(sent, len(events))
                if found.status != "running" and sent >= len(found.events):
                    yield f"event: end\ndata: {found.status}\n\n"
                    return
                if await request.is_disconnected():
                    return
                await asyncio.sleep(0.25)

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})
