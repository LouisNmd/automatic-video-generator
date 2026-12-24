"""What the routes share: the host's context, the working folder, and the few things every domain does.

``create_app`` builds one :class:`Api` per application and hands it to every ``register``: nothing here is global, so
tests open several applications side by side.
"""

from __future__ import annotations

import os
import secrets
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ValidationError

from ..core.config import Settings, resource_path
from ..core.run_lock import RunLockedError, is_locked
from ..workflow import editing
from ..workflow.planning import Plan, plan_run
from ..workflow.refused import Refused
from . import keys as keystore
from . import self_update, store
from .balance_book import BalanceBook, low_balance_warnings, plan_services
from .jobs import JobRegistry, JobView, RunBusyError, worker_env
from .runs import run_folder


@dataclass
class AppContext:
    """What the server needs from the process that hosts it (the window, or a test)."""

    token: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    #: Opens the native folder picker; None when there is no window (browser mode, tests).
    pick_folder: Callable[[str | None], str | None] | None = None
    #: What the update needs from macOS; None = the real one (replaced in the tests).
    update_system: self_update.System | None = None
    #: Shows a folder in the Finder.
    reveal: Callable[[Path], None] | None = None
    #: Front build to serve (``frontend/dist``).
    frontend: Path = field(default_factory=lambda: resource_path("frontend/dist"))
    #: Engine tasks (worker subprocesses) started by this app.
    jobs: JobRegistry = field(default_factory=lambda: JobRegistry(env=lambda: worker_env(require_workdir())))


@contextmanager
def answers() -> Iterator[None]:
    """A refusal of the workflow as an HTTP answer: busy run or refused change 409, wrong value 422."""
    try:
        yield
    except (RunLockedError, Refused) as e:
        raise HTTPException(409, str(e)) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


def current_workdir() -> Path | None:
    workdir = store.load_config().workdir
    return Path(workdir) if workdir else None


def use_workdir(workdir: Path | None) -> None:
    """The engine code running in this process (run list, paths) resolves its data in ``workdir``."""
    os.environ["VIDEO_GEN_APP"] = "1"
    if workdir is not None:
        os.environ["VIDEO_GEN_DATA"] = str(workdir)


def require_workdir() -> Path:
    workdir = current_workdir()
    if workdir is None:
        raise HTTPException(409, "Choisissez d'abord le dossier de travail (Réglages).")
    return workdir


def output_dir() -> Path:
    return require_workdir() / "output"


def default_reveal(path: Path) -> None:
    opener = "open" if sys.platform == "darwin" else "xdg-open"
    subprocess.Popen([opener, str(path)])


def validation_messages(error: ValidationError) -> list[str]:
    """Pydantic errors as short French lines (``voice.speed : nombre attendu``)."""
    translations = {
        "float_parsing": "nombre attendu",
        "int_parsing": "nombre entier attendu",
        "bool_parsing": "oui/non attendu",
        "missing": "valeur obligatoire",
        "string_type": "texte attendu",
        "list_type": "liste attendue",
        "extra_forbidden": "réglage inconnu",
    }
    lines = []
    for err in error.errors():
        where = ".".join(str(part) for part in err["loc"]) or "réglages"
        lines.append(f"{where} : {translations.get(err['type'], err['msg'])}")
    return lines


class ScriptSaved(BaseModel):
    check: editing.ScriptCheck
    #: What the next "Reprendre" will redo, and its cost.
    plan: Plan
    #: The clips the next "Animer" would make (scenes whose prompt or shot changed); nothing is paid here.
    clip_plan: Plan | None = None


@dataclass
class Api:
    """What the routes of one application use."""

    ctx: AppContext
    updater: self_update.SelfUpdater
    balances: BalanceBook = field(init=False)

    def settings(self) -> Settings:
        try:
            return store.load_settings_for_app()
        except ValueError:
            return Settings()

    def voice_settings(self) -> Settings:
        """The settings with the ElevenLabs key, for what asks the service directly."""
        settings = self.settings()
        settings.elevenlabs_api_key = keystore.get_key("ELEVENLABS_API_KEY")
        if not settings.elevenlabs_api_key:
            raise HTTPException(409, "Saisissez d'abord votre clé ElevenLabs (Réglages › Clés API).")
        return settings

    def claude_settings(self, settings: Settings) -> Settings:
        """``settings`` with the Claude key, for the short translation asked directly (#466)."""
        settings = settings.model_copy()
        settings.anthropic_api_key = keystore.get_key("ANTHROPIC_API_KEY") or settings.anthropic_api_key
        if not settings.anthropic_api_key:
            raise HTTPException(409, "Saisissez d'abord votre clé Claude (Réglages › Clés API).")
        return settings

    def run_dir(self, run: str) -> Path:
        folder = run_folder(output_dir(), run)
        if folder is None:
            raise HTTPException(404, "Run introuvable")
        return folder

    def busy(self, run: str, run_dir: Path) -> None:
        if self.ctx.jobs.running_for(run) is not None or is_locked(run_dir):
            raise HTTPException(409, "Ce run est déjà en cours de traitement : attendez la fin de la tâche en cours.")

    def editable(self, run: str) -> Path:
        """The folder of a run that a request may change now."""
        run_dir = self.run_dir(run)
        self.busy(run, run_dir)
        return run_dir

    def start(self, args: list[str], label: str, run: str | None = None, run_dir: Path | None = None) -> JobView:
        try:
            return self.ctx.jobs.start(args, label, run, run_dir).view(events=False)
        except RunBusyError as e:
            raise HTTPException(409, str(e)) from e

    def needs_confirmation(self, plan: Plan) -> JSONResponse:
        """The 409 that shows the price of a paid action before it is confirmed."""
        # Low-balance alert (#125): from the cache, or one short read; no balance known = no alert, never an error.
        settings = self.settings()
        needed = set(plan_services(plan, settings))
        plan.warnings = low_balance_warnings(plan, settings, self.balances.for_plan(needed))
        return JSONResponse(
            {"detail": "Action payante : confirmez le coût estimé.", "plan": plan.model_dump(mode="json")},
            status_code=409,
        )

    def save_edited(
        self,
        run_dir: Path,
        settings: Settings,
        before: dict[str, Any],
        raw: dict[str, Any],
        silent: bool = False,
        plans_only: bool = False,
    ) -> ScriptSaved:
        """Write an edited script (see :func:`~..workflow.editing.save_edited`) and tell what it changes."""
        try:
            check = editing.save_edited(run_dir, settings, before, raw, silent, plans_only)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        return ScriptSaved(
            check=check,
            plan=plan_run(run_dir, settings, "resume"),
            clip_plan=plan_run(run_dir, settings, "animate"),
        )
