"""The app itself: health, working folder, install check, bug report, clipboard, links."""

from __future__ import annotations

import os
import subprocess
import sys
import webbrowser
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from ... import __version__
from ...core import task_log
from ...core.config import Settings
from ...core.files import expand
from ...core.redact import redact
from ...core.run_state import (
    FINAL,
    RunState,
)
from ...engines.publishing.cover import COVER
from ...engines.publishing.kit import allowed_to_open
from .. import keys as keystore
from .. import store
from ..bug_report import build_report
from ..clipboard import copy_to_clipboard
from ..context import (
    Api,
    current_workdir,
    default_reveal,
    output_dir,
    require_workdir,
    use_workdir,
)
from ..health import Check, installation_report
from ..jobs import Job, task_record
from ..runs import run_folder


class AppInfo(BaseModel):
    version: str
    workdir: str | None
    default_workdir: str
    settings_file: str
    can_pick_folder: bool


class WorkdirRequest(BaseModel):
    path: str


class PickFolderRequest(BaseModel):
    #: Folder where the picker opens (a typed path, ``~`` accepted); None = the home folder.
    start: str | None = None


class PickedFolder(BaseModel):
    path: str | None


class OpenRequest(BaseModel):
    #: A run folder name, or None for the working folder itself.
    run: str | None = None


class Health(BaseModel):
    ok: bool
    version: str


class ClipboardText(BaseModel):
    text: str = Field(max_length=20000)


class OpenUrl(BaseModel):
    url: str = Field(max_length=2000)
    #: The run whose recorded publication links may be opened too.
    run: str | None = None


class RevealRequest(BaseModel):
    file: Literal["final", "cover"] = "final"


class Done(BaseModel):
    ok: bool = True
    #: What the app does itself (the page of the platform, the Finder, the clipboard) cannot happen outside macOS:
    #: the front then falls back to the browser's own way, or shows ``detail``.
    done: bool = True
    detail: str = ""


class BugReportRequest(BaseModel):
    #: The scene shown (0-based).
    scene: int | None = None
    note: str = Field(default="", max_length=4000)


class BugReportView(BaseModel):
    title: str
    text: str
    omitted: list[str]
    size: int


def _info(api: Api) -> AppInfo:
    workdir = current_workdir()
    return AppInfo(
        version=__version__,
        workdir=str(workdir) if workdir else None,
        default_workdir=str(store.default_workdir()),
        settings_file=str(store.settings_path()),
        can_pick_folder=api.ctx.pick_folder is not None,
    )


def register(app: FastAPI, api: Api) -> None:
    @app.get("/api/health", response_model=Health)
    def health() -> Health:
        return Health(ok=True, version=__version__)

    @app.get("/api/app", response_model=AppInfo)
    def app_info() -> AppInfo:
        return _info(api)

    @app.put("/api/app/workdir", response_model=AppInfo)
    def set_workdir(body: WorkdirRequest) -> AppInfo:
        path = Path(body.path).expanduser()
        if not path.is_absolute():
            raise HTTPException(422, "Indiquez un chemin complet (par exemple ~/Documents/Video Generator).")
        try:
            path.mkdir(parents=True, exist_ok=True)
            (path / "output").mkdir(exist_ok=True)
        except OSError as e:
            raise HTTPException(422, f"Impossible de créer ce dossier : {e}") from e
        config = store.load_config()
        config.workdir = str(path.resolve())
        store.save_config(config)
        use_workdir(path.resolve())
        return _info(api)

    @app.post("/api/app/pick-folder", response_model=PickedFolder)
    def pick_any_folder(body: PickFolderRequest | None = None) -> PickedFolder:
        """The folder chosen in the system picker (for a setting of the form). 501 without a window."""
        if api.ctx.pick_folder is None:
            raise HTTPException(501, "Sélecteur de dossier indisponible : saisissez le chemin.")
        typed = (body.start if body else None) or ""
        folder = expand(typed)
        start = str(folder) if folder is not None and folder.is_absolute() and folder.is_dir() else None
        return PickedFolder(path=api.ctx.pick_folder(start))

    @app.post("/api/app/workdir/pick", response_model=PickedFolder)
    def pick_workdir() -> PickedFolder:
        if api.ctx.pick_folder is None:
            raise HTTPException(501, "Sélecteur de dossier indisponible : saisissez le chemin.")
        start = current_workdir() or store.default_workdir().parent
        return PickedFolder(path=api.ctx.pick_folder(str(start)))

    @app.post("/api/app/open")
    def reveal(body: OpenRequest) -> dict[str, bool]:
        folder = require_workdir()
        if body.run is not None:
            run = run_folder(folder / "output", body.run)
            if run is None:
                raise HTTPException(404, "Run introuvable")
            folder = run
        (api.ctx.reveal or default_reveal)(folder)
        return {"ok": True}


def register_bug_report(app: FastAPI, api: Api) -> None:
    def _secrets() -> list[str]:
        return [os.environ.get(name, "") for name in keystore.KEY_NAMES] + keystore.secret_values()

    def _keys_set() -> dict[str, bool]:
        try:
            return keystore.key_status()
        except keystore.KeychainUnavailableError:
            return {}

    def _record_task(job: Job, status: str) -> None:
        folder = run_folder(output_dir(), job.run) if job.run else None
        if folder is None:
            return
        secrets = _secrets()
        record = task_record(job, status, lambda text: redact(text, secrets, current_workdir()))
        task_log.append(folder, record)

    api.ctx.jobs.on_end = _record_task

    def _bug_report(run_dir: Path | None, body: BugReportRequest) -> BugReportView:
        secrets = _secrets()
        tasks = None
        if run_dir is None:
            tasks = [
                task_record(j, j.status, lambda t: redact(t, secrets, current_workdir())) for j in api.ctx.jobs.all()
            ]
        built = build_report(
            api.settings(),
            run_dir,
            scene=body.scene,
            note=body.note,
            keys_set=_keys_set(),
            secrets=secrets,
            workdir=current_workdir(),
            tasks=tasks[::-1] if tasks else None,
            mode="app",
            update_log=api.updater.log_tail() if run_dir is None else None,
        )
        return BugReportView(title=built.title, text=built.text, omitted=built.omitted, size=built.size)

    @app.post("/api/bug-report", response_model=BugReportView)
    def app_bug_report(body: BugReportRequest) -> BugReportView:
        """The report of the app alone (read only, free)."""
        return _bug_report(None, body)

    @app.post("/api/runs/{run}/bug-report", response_model=BugReportView)
    def run_bug_report(run: str, body: BugReportRequest) -> BugReportView:
        """The report of one video (read only, free, even while a task works on it)."""
        return _bug_report(api.run_dir(run), body)


def register_desktop(app: FastAPI, api: Api) -> None:
    @app.post("/api/clipboard", response_model=Done)
    def clipboard(body: ClipboardText) -> Done:
        """Copy a text with ``pbcopy`` (``clipboard.copy_to_clipboard``: UTF-8, checked, never logged).

        ``navigator.clipboard`` is not guaranteed in the window of the app (WKWebView): the front tries this first.
        Outside macOS (CI, ``--browser``) the copy is left to the browser."""
        if sys.platform != "darwin":
            return Done(done=False, detail="La copie se fait dans le navigateur.")
        if not copy_to_clipboard(body.text):
            return Done(done=False, detail="pbcopy a échoué : la copie se fait dans le navigateur.")
        return Done()

    @app.post("/api/open-url", response_model=Done)
    def open_url(body: OpenUrl) -> Done:
        """Open a page in the default browser: only the upload pages and the links recorded for a publication."""
        links: list[str] = []
        if body.run:
            try:
                links = [p.url for p in RunState.load(api.run_dir(body.run)).published.values() if p.url]
            except HTTPException:
                links = []
        if not allowed_to_open(body.url, links):
            raise HTTPException(422, "Cette adresse ne peut pas être ouverte depuis l'application.")
        if webbrowser.open(body.url.strip()):
            return Done()
        return Done(done=False, detail="Le navigateur n'a pas pu être ouvert : ouvrez la page vous-même.")

    @app.post("/api/runs/{run}/reveal", response_model=Done)
    def reveal_file(run: str, body: RevealRequest) -> Done:
        """Show the video (or the cover) in the Finder (``open -R``), to drag it into the upload page."""
        run_dir = api.run_dir(run)
        target = (run_dir / (FINAL if body.file == "final" else COVER)).resolve()
        if not target.is_relative_to(run_dir.resolve()) or not target.is_file():
            raise HTTPException(404, "Fichier introuvable : assemblez la vidéo (ou choisissez la couverture) d'abord.")
        if sys.platform != "darwin":
            return Done(done=False, detail=f"Le fichier est dans le dossier : {target.parent}")
        try:
            subprocess.run(["open", "-R", str(target)], check=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            return Done(done=False, detail=f"Le Finder n'a pas pu s'ouvrir. Le fichier est dans : {target.parent}")
        return Done()

    @app.get("/api/install", response_model=list[Check])
    def install() -> list[Check]:
        try:
            settings = store.load_settings_for_app()
        except ValueError:
            settings = Settings()
        try:
            status = keystore.key_status()
            keychain = None
        except keystore.KeychainUnavailableError as e:
            status, keychain = {}, Check(id="keychain", label="Trousseau macOS", level="error", detail=str(e))
        checks = installation_report(settings, status, current_workdir())
        return [keychain, *checks] if keychain else checks
