"""Local API of the app (FastAPI), bound to 127.0.0.1 on a random port.

Security: only the app's own window may call it.

- A random token is required on every request (``/api/health`` excepted): the
  window opens ``/?token=…``, which sets an ``HttpOnly``, ``SameSite=Strict``
  cookie and redirects; later requests carry the cookie (or the
  ``X-Video-Gen-Token`` header, for scripts and tests).
- The ``Host`` header must be ``127.0.0.1`` or ``localhost`` (blocks DNS rebinding).
- A request that changes something and comes from another origin is refused.
- No CORS headers: another web page cannot read any answer.

Paths sent by the front are never used as such: runs are named by their
folder name, files are resolved inside their run folder.
"""

from __future__ import annotations

import asyncio
import os
import secrets
import subprocess
import sys
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    StreamingResponse,
)
from pydantic import BaseModel, ValidationError

from .. import __version__
from ..config import Settings, resource_path
from . import keys as keystore
from . import store
from .costs_report import CostsReport, report, to_csv
from .health import Check, installation_report
from .run_detail import RunDetail, build_detail, watch_run
from .runs import RunSummary, list_runs, run_folder
from .updates import UpdateInfo, check_for_update

TOKEN_COOKIE = "vg_token"
TOKEN_HEADER = "X-Video-Gen-Token"
_LOCAL_HOSTS = {"127.0.0.1", "localhost"}


@dataclass
class AppContext:
    """What the server needs from the process that hosts it (the window, or a test)."""

    token: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    #: Opens the native folder picker; None when there is no window (browser mode, tests).
    pick_folder: Callable[[str | None], str | None] | None = None
    #: Shows a folder in the Finder.
    reveal: Callable[[Path], None] | None = None
    #: Front build to serve (``frontend/dist``).
    frontend: Path = field(default_factory=lambda: resource_path("frontend/dist"))


# ----------------------------------------------------------------------------- models


class AppInfo(BaseModel):
    version: str
    workdir: str | None
    default_workdir: str
    settings_file: str
    can_pick_folder: bool


class WorkdirRequest(BaseModel):
    path: str


class PickedFolder(BaseModel):
    path: str | None


class OpenRequest(BaseModel):
    #: A run folder name, or None for the working folder itself.
    run: str | None = None


class KeyState(BaseModel):
    name: str
    label: str
    purpose: str
    url: str
    set: bool


class KeyValue(BaseModel):
    value: str


class SettingsPayload(BaseModel):
    values: dict[str, Any]


class SettingsState(BaseModel):
    values: dict[str, Any]
    file: str


class Health(BaseModel):
    ok: bool
    version: str


# ----------------------------------------------------------------------------- helpers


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


def _info(ctx: AppContext) -> AppInfo:
    workdir = current_workdir()
    return AppInfo(
        version=__version__,
        workdir=str(workdir) if workdir else None,
        default_workdir=str(store.default_workdir()),
        settings_file=str(store.settings_path()),
        can_pick_folder=ctx.pick_folder is not None,
    )


def _key_states() -> list[KeyState]:
    status = keystore.key_status()
    return [
        KeyState(name=spec.name, label=spec.label, purpose=spec.purpose, url=spec.url, set=status[spec.name])
        for spec in keystore.KEYS
    ]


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


# ----------------------------------------------------------------------------- app


def create_app(ctx: AppContext | None = None) -> FastAPI:
    ctx = ctx or AppContext()
    app = FastAPI(title="Video Generator", version=__version__, docs_url=None, redoc_url=None)
    app.state.ctx = ctx
    use_workdir(current_workdir())

    @app.exception_handler(keystore.KeychainUnavailableError)
    async def keychain_error(request: Request, error: keystore.KeychainUnavailableError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status_code=503)

    @app.middleware("http")
    async def guard(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        host = (request.headers.get("host") or "").rsplit(":", 1)[0].strip("[]")
        if host not in _LOCAL_HOSTS:
            return JSONResponse({"detail": "Hôte refusé"}, status_code=403)
        origin = request.headers.get("origin")
        if request.method not in ("GET", "HEAD", "OPTIONS") and origin:
            origin_host = origin.split("://", 1)[-1].rsplit(":", 1)[0]
            if origin_host not in _LOCAL_HOSTS:
                return JSONResponse({"detail": "Origine refusée"}, status_code=403)
        if request.url.path == "/api/health":
            return await call_next(request)
        given = request.query_params.get("token")
        if given is not None and request.method == "GET" and secrets.compare_digest(given, ctx.token):
            # Opening URL of the window: keep the token in a cookie and drop it from the address.
            redirect = RedirectResponse(request.url.remove_query_params("token").path or "/", status_code=303)
            redirect.set_cookie(TOKEN_COOKIE, ctx.token, httponly=True, samesite="strict")
            return redirect
        token = request.headers.get(TOKEN_HEADER) or request.cookies.get(TOKEN_COOKIE) or ""
        if not secrets.compare_digest(token, ctx.token):
            if request.url.path.startswith("/api/"):
                return JSONResponse({"detail": "Jeton manquant ou invalide"}, status_code=401)
            return HTMLResponse(
                "<h1>Accès refusé</h1><p>Ouvrez Video Generator depuis l'application.</p>", status_code=401
            )
        return await call_next(request)

    @app.get("/api/health", response_model=Health)
    def health() -> Health:
        return Health(ok=True, version=__version__)

    # ------------------------------------------------------------- working folder

    @app.get("/api/app", response_model=AppInfo)
    def app_info() -> AppInfo:
        return _info(ctx)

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
        return _info(ctx)

    @app.post("/api/app/workdir/pick", response_model=PickedFolder)
    def pick_workdir() -> PickedFolder:
        if ctx.pick_folder is None:
            raise HTTPException(501, "Sélecteur de dossier indisponible : saisissez le chemin.")
        start = current_workdir() or store.default_workdir().parent
        return PickedFolder(path=ctx.pick_folder(str(start)))

    @app.post("/api/app/open")
    def reveal(body: OpenRequest) -> dict[str, bool]:
        folder = require_workdir()
        if body.run is not None:
            run = run_folder(folder / "output", body.run)
            if run is None:
                raise HTTPException(404, "Run introuvable")
            folder = run
        (ctx.reveal or default_reveal)(folder)
        return {"ok": True}

    # ------------------------------------------------------------- runs

    def _settings() -> Settings:
        try:
            return store.load_settings_for_app()
        except ValueError:
            return Settings()

    @app.get("/api/runs", response_model=list[RunSummary])
    def runs() -> list[RunSummary]:
        return list_runs(output_dir())

    def _run(run: str) -> Path:
        folder = run_folder(output_dir(), run)
        if folder is None:
            raise HTTPException(404, "Run introuvable")
        return folder

    @app.get("/api/runs/{run}", response_model=RunDetail)
    def run_detail(run: str) -> RunDetail:
        return build_detail(_run(run), _settings())

    @app.get("/api/runs/{run}/events", include_in_schema=False)
    async def run_events(run: str, request: Request) -> StreamingResponse:
        """Server-sent events: the front reloads the run when a task changes its files."""
        folder = _run(run)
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
        folder = _run(run)
        target = (folder / path).resolve()
        if not target.is_relative_to(folder.resolve()) or not target.is_file():
            raise HTTPException(404, "Fichier introuvable")
        # A versioned URL changes with the file: it may be cached; an unversioned one never.
        cache = "private, max-age=31536000, immutable" if v else "no-store"
        return FileResponse(target, headers={"Cache-Control": cache})

    # ------------------------------------------------------------- keys and settings

    @app.get("/api/keys", response_model=list[KeyState])
    def keys() -> list[KeyState]:
        return _key_states()

    @app.put("/api/keys/{name}", response_model=list[KeyState])
    def set_key(name: str, body: KeyValue) -> list[KeyState]:
        if name not in keystore.KEY_NAMES:
            raise HTTPException(404, "Clé inconnue")
        if not body.value.strip():
            raise HTTPException(422, "Valeur vide : utilisez « Supprimer » pour retirer une clé.")
        keystore.set_key(name, body.value)
        return _key_states()

    @app.delete("/api/keys/{name}", response_model=list[KeyState])
    def delete_key(name: str) -> list[KeyState]:
        if name not in keystore.KEY_NAMES:
            raise HTTPException(404, "Clé inconnue")
        keystore.delete_key(name)
        return _key_states()

    @app.get("/api/settings", response_model=SettingsState)
    def get_settings() -> SettingsState:
        return SettingsState(values=store.stored_settings_data(), file=str(store.settings_path()))

    @app.put("/api/settings", response_model=SettingsState)
    def put_settings(body: SettingsPayload) -> SettingsState:
        try:
            store.save_settings(body.values)
        except ValidationError as e:
            raise HTTPException(422, validation_messages(e)) from e
        return SettingsState(values=store.stored_settings_data(), file=str(store.settings_path()))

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

    # ------------------------------------------------------------- costs

    @app.get("/api/costs", response_model=CostsReport)
    def costs(
        start: date | None = None,
        end: date | None = None,
        run: str | None = None,
        service: str | None = None,
        step: str | None = None,
    ) -> CostsReport:
        return report(require_workdir(), _settings(), start=start, end=end, run=run, service=service, step=step)

    @app.get("/api/costs.csv", response_class=PlainTextResponse)
    def costs_csv(
        start: date | None = None,
        end: date | None = None,
        run: str | None = None,
        service: str | None = None,
        step: str | None = None,
    ) -> PlainTextResponse:
        settings = _settings()
        data = report(require_workdir(), settings, start=start, end=end, run=run, service=service, step=step)
        return PlainTextResponse(
            "\ufeff" + to_csv(data.entries, settings.pricing.usd_to_eur),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="couts-video-generator.csv"'},
        )

    @app.get("/api/update", response_model=UpdateInfo)
    def update() -> UpdateInfo:
        return check_for_update()

    # ------------------------------------------------------------- front

    @app.get("/{full_path:path}", include_in_schema=False)
    def front(full_path: str) -> Response:
        if full_path.startswith("api/"):
            raise HTTPException(404, "Route inconnue")
        dist = ctx.frontend.resolve()
        target = (dist / full_path).resolve()
        if full_path and target.is_relative_to(dist) and target.is_file():
            return FileResponse(target)
        index = dist / "index.html"
        if index.is_file():
            return FileResponse(index, headers={"Cache-Control": "no-store"})
        return HTMLResponse(
            "<h1>Interface non compilée</h1><p>Lancez <code>npm ci && npm run build</code> dans "
            "<code>frontend/</code>, puis rechargez.</p>",
            status_code=503,
        )

    return app
