"""The « Titre » block of « Publication » (#425): pairs, choice, paid search (409 + plan until confirmed)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from ...core import run_files
from ...core import run_state as rs
from ...core.config import Settings
from ...core.run_lock import RunLockedError, run_lock
from ...core.script_models import Script
from ...engines.titles.title_engine import AIMED_CHARS, Chosen, Pair, Refused, read_titles, text_hash
from ...workflow import editing
from ...workflow.estimates import estimate_titles
from ...workflow.planning import Plan
from ..jobs import JobView


class TitlesView(BaseModel):
    title: str = ""
    #: Beyond this many characters a phone may cut the title (information only).
    aimed_chars: int = AIMED_CHARS
    #: What a search costs (dollars), shown beside the button.
    usd_low: float
    usd_high: float
    searched: bool = False
    finalists: list[Pair] = []
    refused: list[Refused] = []
    #: The spoken texts changed since the search.
    outdated: bool = False
    chosen: Chosen = Chosen()


class TitleChoice(BaseModel):
    """What is taken: a title, a thumbnail text, or both (a proposal or typed by the person). None = unchanged."""

    title: str | None = None
    thumbnail: str | None = None


class SearchRequest(BaseModel):
    confirmed: bool = False


def register(
    app: FastAPI,
    run_path: Callable[[str], Path],
    editable: Callable[[str], Path],
    settings: Callable[[], Settings],
    start: Callable[..., JobView],
    needs_confirmation: Callable[[Plan], Any],
    save_script: Callable[[Path, Settings, dict[str, Any], dict[str, Any]], Any],
) -> None:
    def view(run_dir: Path) -> TitlesView:
        cfg = rs.settings_of_run(run_dir, settings())
        estimate = estimate_titles(cfg)
        data = read_titles(run_dir)
        found = TitlesView(usd_low=estimate.usd_low, usd_high=estimate.usd_high, chosen=data.chosen)
        try:
            raw = run_files.read_script(run_dir)
        except ValueError:
            return found
        found.title = str(raw.get("title", ""))
        if data.searches:
            last = data.searches[-1]
            found.searched, found.finalists, found.refused = True, last.finalists, last.refused
            try:
                found.outdated = text_hash(Script.model_validate(raw)) != last.text_hash
            except ValueError:
                found.outdated = True
        return found

    @app.get("/api/runs/{run}/titles", response_model=TitlesView)
    def get_titles(run: str) -> TitlesView:
        return view(run_path(run))

    @app.post("/api/runs/{run}/titles/search", response_model=JobView)
    def search_titles(run: str, body: SearchRequest) -> Any:
        run_dir = editable(run)
        cfg = rs.settings_of_run(run_dir, settings())
        try:
            run_files.read_script(run_dir)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        plan = Plan(action="titles")
        plan.add("titles", "Proposer des titres (Claude)", estimate_titles(cfg), count=1)
        if not body.confirmed:
            return needs_confirmation(plan)
        return start(["titles", str(run_dir)], "Proposer des titres", run, run_dir)

    @app.put("/api/runs/{run}/titles/choice", response_model=TitlesView)
    def choose(run: str, body: TitleChoice) -> TitlesView:
        """Free. The title goes into the script (the same way as « Modifier les textes »), the text into titles.json."""
        run_dir = editable(run)
        cfg = rs.settings_of_run(run_dir, settings())
        title = None if body.title is None else body.title.strip()
        if title == "":
            raise HTTPException(422, "Le titre ne peut pas être vide.")
        try:
            with run_lock(run_dir, "titles"):
                if title is not None:
                    try:
                        before = run_files.read_script(run_dir)
                        raw = editing.apply_patch(before, editing.ScriptPatch(title=title))
                    except ValueError as e:
                        raise HTTPException(422, str(e)) from e
                    if raw != before:
                        save_script(run_dir, cfg, before, raw)
                data = read_titles(run_dir)
                if title is not None:
                    data.chosen.title = title
                if body.thumbnail is not None:
                    data.chosen.thumbnail = " ".join(body.thumbnail.split()) or None
                data.save(run_dir)
        except RunLockedError as e:
            raise HTTPException(409, str(e)) from e
        return view(run_dir)
