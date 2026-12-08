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
import json
import os
import secrets
import subprocess
import sys
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Literal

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
from ..planning import Plan, plan_new_video, plan_run
from . import editing, store
from . import keys as keystore
from .costs_report import CostsReport, report, to_csv
from .health import Check, installation_report
from .jobs import JobRegistry, JobView, RunBusyError, worker_env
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
    #: Engine tasks (worker subprocesses) started by this app.
    jobs: JobRegistry = field(default_factory=lambda: JobRegistry(env=lambda: worker_env(require_workdir())))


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


class NewVideo(BaseModel):
    topic: str
    confirmed: bool = False


class SuggestRequest(BaseModel):
    count: int = 8
    seed: str | None = None


class RunAction(BaseModel):
    """A task on a run. Paid actions need ``confirmed`` (the front shows the plan and its cost first)."""

    action: Literal["resume", "regenerate", "animate", "assemble"]
    step: Literal["script", "factcheck", "voice", "visuals", "captions", "clips"] | None = None
    scenes: list[int] | None = None
    accept_factcheck: bool = False
    confirmed: bool = False


class ScriptSaved(BaseModel):
    check: editing.ScriptCheck
    #: What the next "Reprendre" will redo, and its cost.
    plan: Plan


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


def action_args(body: RunAction, run_dir: Path) -> list[str]:
    if body.action == "regenerate":
        if body.step is None:
            raise HTTPException(422, "Indiquez l'étape à refaire")
        if body.step == "script" and body.scenes:
            raise HTTPException(422, "Le script est toujours refait en entier")
        args = ["regenerate", str(run_dir), body.step]
        for scene in sorted(set(body.scenes or [])):
            args += ["--scene", str(scene)]
        return args
    args = [body.action, str(run_dir)]
    return args + (["--accept-factcheck"] if body.accept_factcheck else [])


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

    # ------------------------------------------------------------- tasks

    def _busy(run: str, run_dir: Path) -> None:
        from ..run_lock import is_locked

        if ctx.jobs.running_for(run) is not None or is_locked(run_dir):
            raise HTTPException(409, "Ce run est déjà en cours de traitement : attendez la fin de la tâche en cours.")

    def _start(args: list[str], label: str, run: str | None = None, run_dir: Path | None = None) -> JobView:
        try:
            return ctx.jobs.start(args, label, run, run_dir).view(events=False)
        except RunBusyError as e:
            raise HTTPException(409, str(e)) from e

    def _needs_confirmation(plan: Plan) -> JSONResponse:
        return JSONResponse(
            {"detail": "Action payante : confirmez le coût estimé.", "plan": plan.model_dump(mode="json")},
            status_code=409,
        )

    @app.get("/api/plan/new", response_model=Plan)
    def plan_new() -> Plan:
        return plan_new_video(_settings())

    @app.post("/api/runs", response_model=JobView)
    def new_video(body: NewVideo) -> Response | JobView:
        topic = body.topic.strip()
        if not topic:
            raise HTTPException(422, "Indiquez un sujet")
        require_workdir()
        plan = plan_new_video(_settings())
        if plan.paid and not body.confirmed:
            return _needs_confirmation(plan)
        return _start(["generate", topic], f"Nouvelle vidéo : {topic}")

    @app.post("/api/suggest", response_model=JobView)
    def suggest(body: SuggestRequest) -> JobView:
        require_workdir()
        args = ["suggest", "--count", str(max(1, min(20, body.count))), "--json"]
        if body.seed and body.seed.strip():
            args += ["--seed", body.seed.strip()]
        return _start(args, "Suggestions de thèmes")

    @app.get("/api/runs/{run}/plan", response_model=Plan)
    def run_plan(
        run: str,
        action: Literal["resume", "regenerate", "animate", "assemble"] = "resume",
        step: str | None = None,
        scenes: str | None = None,
    ) -> Plan:
        chosen = [int(n) for n in scenes.split(",") if n.strip().isdigit()] if scenes else None
        try:
            return plan_run(_run(run), _settings(), action, step, chosen)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e

    @app.post("/api/runs/{run}/jobs", response_model=JobView)
    def run_job(run: str, body: RunAction) -> Response | JobView:
        run_dir = _run(run)
        _busy(run, run_dir)
        try:
            plan = plan_run(run_dir, _settings(), body.action, body.step, body.scenes)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        if (plan.paid or body.accept_factcheck) and not body.confirmed:
            return _needs_confirmation(plan)
        return _start(action_args(body, run_dir), action_label(body), run, run_dir)

    @app.get("/api/jobs", response_model=list[JobView])
    def jobs(run: str | None = None) -> list[JobView]:
        return [job.view(events=False) for job in ctx.jobs.all() if run is None or job.run == run]

    @app.get("/api/jobs/{job_id}", response_model=JobView)
    def job(job_id: str) -> JobView:
        found = ctx.jobs.get(job_id)
        if found is None:
            raise HTTPException(404, "Tâche introuvable")
        return found.view()

    @app.post("/api/jobs/{job_id}/stop", response_model=JobView)
    def stop_job(job_id: str) -> JobView:
        if ctx.jobs.get(job_id) is None:
            raise HTTPException(404, "Tâche introuvable")
        return ctx.jobs.stop(job_id).view(events=False)

    @app.get("/api/jobs/{job_id}/events", include_in_schema=False)
    async def job_events(job_id: str, request: Request, start: int = 0) -> StreamingResponse:
        """Server-sent events of a task: past events first, then the new ones, until it ends."""
        found = ctx.jobs.get(job_id)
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

    # ------------------------------------------------------------- corrections

    def _editable(run: str) -> Path:
        run_dir = _run(run)
        _busy(run, run_dir)
        return run_dir

    @app.post("/api/runs/{run}/script/check", response_model=editing.ScriptCheck)
    def check_script(run: str, patch: editing.ScriptPatch) -> editing.ScriptCheck:
        try:
            raw = editing.apply_patch(editing.read_script(_run(run)), patch)
        except ValueError as e:
            return editing.ScriptCheck(valid=False, error=str(e))
        return editing.check_script(raw, _settings())

    @app.put("/api/runs/{run}/script", response_model=ScriptSaved)
    def save_script(run: str, patch: editing.ScriptPatch) -> ScriptSaved:
        run_dir = _editable(run)
        settings = _settings()
        try:
            raw = editing.apply_patch(editing.read_script(run_dir), patch)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        check = editing.check_script(raw, settings)
        if not check.valid:
            raise HTTPException(422, check.error or "Script invalide")
        editing.save_script(run_dir, raw)
        return ScriptSaved(check=check, plan=plan_run(run_dir, settings, "resume"))

    @app.put("/api/runs/{run}/images/{kind}/{name}", response_model=Plan)
    async def drop_image(run: str, kind: str, name: str, request: Request) -> Plan:
        run_dir = _editable(run)
        try:
            stem = editing.image_stem(run_dir, editing.read_script(run_dir), kind, name)
            editing.drop_image(stem, await request.body())
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        return plan_run(run_dir, _settings(), "resume")

    @app.delete("/api/runs/{run}/images/cast/{name}", response_model=Plan)
    def redraw_character(run: str, name: str, confirmed: bool = False) -> Response | Plan:
        """Remove a character's reference image: redrawn at the next "Reprendre", with every shot showing it."""
        run_dir = _editable(run)
        try:
            stem = editing.image_stem(run_dir, editing.read_script(run_dir), "cast", name)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        if not confirmed:
            return _needs_confirmation(_redraw_plan(run_dir, name))
        editing.delete_image(stem)
        return plan_run(run_dir, _settings(), "resume")

    def _redraw_plan(run_dir: Path, name: str) -> Plan:
        from ..costs import estimate_images

        raw = editing.read_script(run_dir)
        shots = [
            i
            for i, scene in enumerate(raw.get("scenes") or [])
            if name in ((scene.get("shot") or {}).get("characters") or [])
        ]
        plan = Plan(action=f"redessiner {name}")
        label = f"Personnage {name} et les images clés des scènes {', '.join(map(str, shots)) or 'aucune'}"
        plan.add("visuals", label, estimate_images(_settings(), 1 + len(shots)), len(shots))
        plan.notes.append("Les plans redessinés devront aussi être réanimés (clips).")
        return plan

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
