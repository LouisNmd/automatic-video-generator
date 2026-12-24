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

import secrets
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
)
from starlette.exceptions import HTTPException as StarletteHTTPException

from .. import __version__
from ..workflow.validation import (
    for_screen,
)
from . import keys as keystore
from . import self_update, store
from .context import Api, AppContext, current_workdir, use_workdir
from .routes import register_routes

TOKEN_COOKIE = "vg_token"
TOKEN_HEADER = "X-Video-Gen-Token"
_LOCAL_HOSTS = {"127.0.0.1", "localhost"}


def create_app(ctx: AppContext | None = None) -> FastAPI:
    ctx = ctx or AppContext()
    store.migrate_settings()
    keystore.begin_launch()
    app = FastAPI(title="Video Generator", version=__version__, docs_url=None, redoc_url=None)
    app.state.ctx = ctx
    updater = self_update.SelfUpdater(
        ctx.update_system or self_update.current_system(), lambda: ctx.jobs.running_count(), current_workdir
    )
    app.state.updater = updater
    use_workdir(current_workdir())
    api = Api(ctx, updater)

    @app.exception_handler(StarletteHTTPException)
    async def refusal(request: Request, error: StarletteHTTPException) -> Response:
        if isinstance(error.detail, str):
            error = StarletteHTTPException(error.status_code, for_screen(error.detail), error.headers)
        return await http_exception_handler(request, error)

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
        closing = updater.quitting and request.method not in ("GET", "HEAD", "OPTIONS")
        if closing and not request.url.path.startswith("/api/update"):
            return JSONResponse({"detail": "L'application se ferme pour se mettre à jour."}, status_code=409)
        return await call_next(request)

    register_routes(app, api)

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
