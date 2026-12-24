"""Theme suggestions."""

from __future__ import annotations

from fastapi import FastAPI, Response
from pydantic import BaseModel

from ...engines.themes.theme_suggester import SuggestedThemes, load_themes
from ...workflow.estimates import (
    estimate_suggest,
)
from ...workflow.planning import Plan
from ..context import (
    Api,
    require_workdir,
)
from ..jobs import JobView


class SuggestRequest(BaseModel):
    count: int = 8
    seed: str | None = None
    confirmed: bool = False


def register(app: FastAPI, api: Api) -> None:
    @app.get("/api/themes", response_model=SuggestedThemes | None)
    def last_themes() -> SuggestedThemes | None:
        return load_themes(api.settings().output_dir)

    @app.post("/api/suggest", response_model=JobView)
    def suggest(body: SuggestRequest) -> Response | JobView:
        require_workdir()
        count = max(1, min(20, body.count))
        if not body.confirmed:
            plan = Plan(action="suggest")
            plan.add("suggest", "Suggestions de thèmes (Claude)", estimate_suggest(api.settings(), count), count)
            return api.needs_confirmation(plan)
        args = ["suggest", "--count", str(count), "--json"]
        if body.seed and body.seed.strip():
            args += ["--seed", body.seed.strip()]
        return api.start(args, "Suggestions de thèmes")
