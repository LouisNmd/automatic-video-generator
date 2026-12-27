"""Archive pictures of a scene (#305): free search, a paid proposal of words, choosing and removing."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ...connectors import wikimedia as commons
from ...core import run_files
from ...core.config import Settings
from ...core.run_lock import RunLockedError, run_lock
from ...core.run_state import settings_of_run
from ...engines.images.archive import actions
from ...workflow.estimates import estimate_archive_queries
from ...workflow.planning import Plan
from ..jobs import JobView


class ArchiveResults(BaseModel):
    pictures: list[commons.ArchivePicture]


class ChooseArchive(BaseModel):
    title: str = Field(max_length=300)


class QueriesRequest(BaseModel):
    confirmed: bool = False


def register(
    app: FastAPI,
    run_folder: Callable[[str], Path],
    editable: Callable[[str], Path],
    settings_of: Callable[[], Settings],
    start: Callable[..., JobView],
    needs_confirmation: Callable[[Plan], Response],
) -> None:
    def context(run: str, index: int, change: bool = False) -> tuple[Path, Settings]:
        run_dir = editable(run) if change else run_folder(run)
        settings = settings_of_run(run_dir, settings_of())
        if not settings.archive.enabled:
            raise HTTPException(422, "Les images d'archive sont désactivées dans les Réglages.")
        try:
            count = len(run_files.read_script(run_dir).get("scenes") or [])
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        if not 0 <= index < count:
            raise HTTPException(422, f"Scène {index + 1} inconnue")
        return run_dir, settings

    @app.get("/api/runs/{run}/scenes/{index}/archive", response_model=ArchiveResults)
    def search_archive(run: str, index: int, query: str) -> ArchiveResults | Response:
        """One attempt only: the screen waits and asks again, so that it can say why it is waiting."""
        _, settings = context(run, index)
        words = " ".join(query.split())[:500]
        if not words:
            raise HTTPException(422, "Écrivez des mots à chercher.")
        licences: list[str] = list(settings.archive.licenses)
        try:
            title = commons.title_in(words)
            if title:
                return ArchiveResults(pictures=[commons.picture(title, licences, attempts=1)])
            return ArchiveResults(pictures=commons.search(words[:200], licences, attempts=1))
        except commons.ArchiveBusyError as e:
            return JSONResponse({"detail": str(e), "retry_after": e.retry_after}, status_code=503)
        except commons.ArchiveError as e:
            raise HTTPException(422, str(e)) from e

    def changed(run_dir: Path, action: Callable[[], Any]) -> dict[str, bool]:
        try:
            with run_lock(run_dir, "archive"):
                action()
        except RunLockedError as e:
            raise HTTPException(409, str(e)) from e
        except (ValueError, commons.ArchiveError) as e:
            raise HTTPException(422, str(e)) from e
        return {"ok": True}

    @app.put("/api/runs/{run}/scenes/{index}/archive")
    def choose_archive(run: str, index: int, body: ChooseArchive) -> dict[str, bool]:
        run_dir, settings = context(run, index, change=True)
        return changed(run_dir, lambda: actions.use(run_dir, settings, index, body.title))

    @app.delete("/api/runs/{run}/scenes/{index}/archive")
    def remove_archive(run: str, index: int) -> dict[str, bool]:
        run_dir, _ = context(run, index, change=True)
        return changed(run_dir, lambda: actions.remove(run_dir, index))

    @app.post("/api/runs/{run}/scenes/{index}/archive/queries", response_model=JobView)
    def archive_queries(run: str, index: int, body: QueriesRequest) -> Response | JobView:
        run_dir, settings = context(run, index, change=True)
        plan = Plan(action="archive")
        label = f"Mots-clés pour la scène {index + 1} (Claude)"
        plan.add("archive", label, estimate_archive_queries(settings), count=1)
        if not body.confirmed:
            return needs_confirmation(plan)
        args = ["archive-queries", str(run_dir), "--scene", str(index)]
        return start(args, f"Chercher des mots-clés (scène {index + 1})", run, run_dir)
