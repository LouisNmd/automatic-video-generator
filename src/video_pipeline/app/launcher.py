"""Start the app: the local server in a thread, then the pywebview window (or a browser).

``video-gen app``               window (macOS, ``pip install -e ".[app]"``)
``video-gen app --browser``     opens the default browser instead (development, agents)
``video-gen app --headless``    no window: prints ``{"url", "port", "token"}`` as one JSON line and
                                serves until stopped (smoke test of the packaged app)

Closing the window stops the server. If a task is running, the user is asked
first (the task would otherwise be cut short).
"""

from __future__ import annotations

import json
import socket
import sys
import threading
import time
import webbrowser

import uvicorn
from loguru import logger

from ..core.logs import setup_logging
from ..worker import run_worker
from .cli import dispatch
from .context import AppContext
from .self_update import SelfUpdater
from .server import create_app


class LocalServer:
    """Uvicorn on 127.0.0.1, on a port chosen by the system, in a background thread."""

    def __init__(self, ctx: AppContext, port: int = 0) -> None:
        self.ctx = ctx
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", port))
        self.port: int = self.sock.getsockname()[1]
        self.app = create_app(ctx)
        config = uvicorn.Config(self.app, log_level="warning", access_log=False)
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, kwargs={"sockets": [self.sock]}, daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def open_url(self) -> str:
        """First URL of the window: carries the token once, then the cookie takes over."""
        return f"{self.base_url}/?token={self.ctx.token}"

    def start(self, timeout: float = 15.0) -> None:
        self.thread.start()
        deadline = time.monotonic() + timeout
        while not self.server.started:
            if time.monotonic() > deadline or not self.thread.is_alive():
                raise RuntimeError("Le serveur local de l'application n'a pas démarré")
            time.sleep(0.05)

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=10)


def _window(server: LocalServer, updater: SelfUpdater) -> None:
    # Late: the window toolkit, only for the app.
    import webview

    window = webview.create_window(
        "Video Generator", server.open_url, width=1320, height=880, min_size=(980, 640), text_select=True
    )

    def pick_folder(start: str | None) -> str | None:
        result = window.create_file_dialog(webview.FOLDER_DIALOG, directory=start or "")
        return str(result[0]) if result else None

    def on_closing() -> bool:
        count = server.ctx.jobs.running_count()
        if not count or updater.quitting:
            return True
        return bool(
            window.create_confirmation_dialog(
                "Une tâche est en cours",
                f"{count} tâche(s) en cours seront interrompues. Les clips déjà demandés continuent chez le "
                "fournisseur et seront repris sans être payés deux fois. Quitter quand même ?",
            )
        )

    server.ctx.pick_folder = pick_folder
    updater.quit = window.destroy
    window.events.closing += on_closing
    webview.start()


def run_app(browser: bool = False, headless: bool = False, port: int = 0) -> None:

    setup_logging("INFO")
    ctx = AppContext()
    server = LocalServer(ctx, port)
    server.start()
    updater: SelfUpdater = server.app.state.updater
    stopped = threading.Event()
    updater.quit = stopped.set
    logger.info(f"Video Generator : serveur local sur {server.base_url}")
    try:
        if headless:
            print(json.dumps({"url": server.base_url, "port": server.port, "token": ctx.token}), flush=True)
            stopped.wait()
        elif browser:
            webbrowser.open(server.open_url)
            print(f"Interface ouverte dans le navigateur : {server.base_url} (Ctrl+C pour quitter)")
            stopped.wait()
        else:
            try:
                _window(server, updater)
            except ImportError as e:
                raise RuntimeError(
                    'pywebview n\'est pas installé : pip install -e ".[app]" (sur Mac), ou video-gen app --browser'
                ) from e
    except KeyboardInterrupt:
        pass
    finally:
        # Tasks run in their own process group: stop them with the app (clip tasks go on at the provider).
        for job in ctx.jobs.running():
            ctx.jobs.stop(job.id)
        server.stop()


def frozen_main() -> None:
    """Entry point of the packaged app: no argument opens the window, anything else is a CLI command.

    The app starts its engine tasks by running its own executable again with
    ``worker …`` (see :mod:`.jobs`).
    """

    args = [arg for arg in sys.argv[1:] if not arg.startswith("-psn_")]  # macOS process serial number
    dispatch(args or ["app"], lambda browser, headless, port: run_app(browser, headless, port), run_worker)


if __name__ == "__main__":  # pragma: no cover
    frozen_main()
