"""Routes of the update (#366). Nothing (address, path, version) comes from the front: the server decides."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import FastAPI, HTTPException

from .. import updates
from ..self_update import Outcome, Progress, SelfUpdater, UpdateError


class UpdateView(updates.UpdateInfo):
    progress: Progress = Progress()
    #: What the last update gave, until it is dismissed.
    last: Outcome | None = None
    previous_version: str | None = None
    previous_size: int | None = None
    #: A version that did not start and was rolled back.
    failed_version: str | None = None


def register(app: FastAPI, updater: SelfUpdater, on_started: Callable[[], None] | None = None) -> None:
    #: The answer of GitHub, asked once when the app opens and once per click (no token: a limited API).
    cache: list[updates.UpdateInfo] = []

    def view(refresh: bool = False) -> UpdateView:
        if refresh or not cache:
            cache[:] = [updates.check_for_update()]
        reason = updater.unavailable()
        kept = updater.previous()
        return UpdateView(
            **cache[0].model_dump(exclude={"can_install", "reason"}),
            can_install=reason is None,
            reason=reason,
            progress=updater.progress,
            last=updater.outcome(),
            previous_version=kept[0] if kept else None,
            previous_size=kept[1] if kept else None,
            failed_version=updater.failed_version(),
        )

    def act(action: Callable[[], object]) -> UpdateView:
        try:
            action()
        except UpdateError as e:
            raise HTTPException(422, str(e)) from e
        except OSError as e:
            updater.log(f"refus du système : {e}")
            raise HTTPException(
                422,
                "macOS a refusé la modification (Réglages Système › Confidentialité et sécurité › Gestion des apps). "
                "L'ancienne version est intacte.",
            ) from e
        return view()

    @app.get("/api/update", response_model=UpdateView)
    def get_update() -> UpdateView:
        return view()

    @app.post("/api/update/check", response_model=UpdateView)
    def check() -> UpdateView:
        return view(refresh=True)

    @app.get("/api/update/progress", response_model=Progress)
    def progress() -> Progress:
        return updater.progress

    @app.post("/api/update/download", response_model=UpdateView)
    def download() -> UpdateView:
        return act(updater.start_download)

    @app.post("/api/update/cancel", response_model=UpdateView)
    def cancel() -> UpdateView:
        return act(updater.cancel)

    @app.post("/api/update/install", response_model=UpdateView)
    def install() -> UpdateView:
        return act(updater.install)

    @app.post("/api/update/rollback", response_model=UpdateView)
    def rollback() -> UpdateView:
        return act(updater.rollback)

    # ``async``: run by the event loop, so that requests waiting for the keychain can never delay this proof (#419).
    @app.post("/api/update/started")
    async def started() -> dict[str, bool]:
        updater.mark_started()
        if on_started is not None:
            try:
                on_started()
            except OSError as e:
                updater.log(f"démarrage non noté : {e}")
        return {"ok": True}

    @app.post("/api/update/dismiss", response_model=UpdateView)
    def dismiss() -> UpdateView:
        return act(updater.dismiss)
