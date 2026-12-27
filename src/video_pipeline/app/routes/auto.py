"""« Tout faire d'une traite » on a video already there (#528): one confirmation, then one task."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException, Response
from pydantic import BaseModel

from ...workflow.planning import plan_auto
from ..context import Api
from ..jobs import JobView


class AutoStart(BaseModel):
    confirmed: bool = False


def register(app: FastAPI, api: Api) -> None:
    @app.post("/api/runs/{run}/auto", response_model=JobView)
    def start_auto(run: str, body: AutoStart) -> Response | JobView:
        run_dir = api.run_dir(run)
        api.busy(run, run_dir)
        try:
            plan = plan_auto(run_dir, api.settings())
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        # Always asked, even with nothing left to pay: it is the only confirmation of the whole chain.
        if not body.confirmed:
            return api.needs_confirmation(plan)
        return api.start(["auto", str(run_dir)], "Tout faire d'une traite", run, run_dir)
