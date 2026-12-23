"""Download of the parallax models (#422): once, after a click, resumable, checked before being kept.

Addresses, sizes and SHA-256 are fixed in ``motion2d/model.py``; nothing comes from the front. HTTPS only, redirects
only to GitHub. A file is written under a ``.part`` name and renamed once its hash is right; a cancel or a cut keeps
the ``.part`` and the next click goes on from there.
"""

from __future__ import annotations

import shutil
import threading
from collections.abc import Callable
from typing import Any, Literal
from urllib.parse import urljoin, urlsplit

import requests
from loguru import logger
from pydantic import BaseModel

from .motion2d import model as models

__all__ = ["DownloadError", "ModelDownloader", "ModelsProgress", "fetch"]

#: Free space kept beyond what is left to download.
MARGIN = 200_000_000


class DownloadError(Exception):
    """A French message."""


class ModelsProgress(BaseModel):
    phase: Literal["idle", "downloading", "checking", "done", "error"] = "idle"
    received: int = 0
    total: int = 0
    error: str | None = None


def _allowed(url: str) -> bool:
    parts = urlsplit(url)
    host = parts.hostname or ""
    return parts.scheme == "https" and (host == "github.com" or host.endswith(".githubusercontent.com"))


def _open(url: str, start: int) -> Any:
    """The answer for ``url`` from byte ``start``, following redirects one by one."""
    headers = {"Range": f"bytes={start}-"} if start else {}
    for _ in range(6):
        if not _allowed(url):
            raise DownloadError("Adresse de téléchargement refusée (HTTPS et GitHub uniquement).")
        response = requests.get(url, headers=headers, stream=True, timeout=60, allow_redirects=False)
        if response.status_code not in (301, 302, 303, 307, 308):
            response.raise_for_status()
            return response
        url = urljoin(url, response.headers.get("location", ""))
        response.close()
    raise DownloadError("Trop de redirections.")


def fetch(model: models.Model, on_bytes: Callable[[int], None], cancelled: Callable[[], bool]) -> bool:
    """Download ``model`` into its place. False when cancelled (the partial file stays).

    Raises:
        DownloadError: (French) not enough room, a cut, or a file that is not the expected one.
    """
    target = models.model_path(model)
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(f"{target.name}.part")
    have = partial.stat().st_size if partial.is_file() else 0
    if have > model.size:
        partial.unlink()
        have = 0
    left = model.size - have
    if shutil.disk_usage(target.parent).free < left + MARGIN:
        raise DownloadError(f"Pas assez d'espace disque : il faut environ {(left + MARGIN) // 1_000_000} Mo libres.")
    if left:
        with _open(model.url, have) as response:
            if have and response.status_code != 206:
                have = 0  # the server sends the whole file again
            on_bytes(have)
            with partial.open("ab" if have else "wb") as handle:
                for block in response.iter_content(1 << 20):
                    if cancelled():
                        return False
                    handle.write(block)
                    have += len(block)
                    on_bytes(have)
                    if have > model.size:
                        break
    if have < model.size:
        raise DownloadError("Téléchargement interrompu : relancez-le, il reprendra où il en était.")
    if have != model.size or models.file_hash(partial) != model.sha256:
        partial.unlink()
        raise DownloadError("Le fichier reçu n'est pas celui attendu : il a été effacé, rien n'est utilisé.")
    partial.replace(target)
    return True


class ModelDownloader:
    """One per app process; one download at a time."""

    def __init__(self) -> None:
        self.progress = ModelsProgress()
        self._thread: threading.Thread | None = None
        self._cancel = threading.Event()
        self._lock = threading.Lock()

    @staticmethod
    def missing() -> list[models.Model]:
        return [
            m
            for m in models.MODELS
            if not (models.model_path(m).is_file() and models.model_path(m).stat().st_size == m.size)
        ]

    def start(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            todo = self.missing()
            self._cancel.clear()
            self.progress = ModelsProgress(phase="downloading", total=sum(m.size for m in todo))
            self._thread = threading.Thread(target=self._run, args=(todo,), daemon=True)
            self._thread.start()

    def cancel(self) -> None:
        self._cancel.set()
        self.wait()
        self.progress = ModelsProgress()

    def wait(self, timeout: float = 30) -> ModelsProgress:
        if self._thread:
            self._thread.join(timeout)
        return self.progress

    def _run(self, todo: list[models.Model]) -> None:
        before = 0
        total = self.progress.total
        try:
            for model in todo:

                def on_bytes(done: int, before: int = before) -> None:
                    self.progress = ModelsProgress(phase="downloading", received=before + done, total=total)

                if not fetch(model, on_bytes, self._cancel.is_set):
                    return
                before += model.size
            self.progress = ModelsProgress(phase="done", received=total, total=total)
        except DownloadError as e:
            self.progress = ModelsProgress(phase="error", total=total, error=str(e))
        except (requests.RequestException, OSError) as e:
            logger.warning("Téléchargement des outils de parallaxe : {}", e)
            self.progress = ModelsProgress(
                phase="error",
                total=total,
                error="Téléchargement impossible (connexion ?). Relancez-le, il reprendra où il en était.",
            )
