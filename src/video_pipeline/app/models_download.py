"""Download of the parallax models (#422): once, after a click, resumable, checked before being kept.

Addresses, sizes and SHA-256 are fixed in ``motion2d/model.py``; nothing comes from the front. HTTPS only, redirects
only to GitHub. A file is written under a ``.part`` name and renamed once its hash is right; a cancel or a cut keeps
the ``.part`` and the next click goes on from there.
"""

from __future__ import annotations

import threading
from typing import Literal

from loguru import logger
from pydantic import BaseModel

from ..connectors.downloads import DownloadError, NetworkError, fetch
from ..engines.motion2d import model as models

__all__ = ["ModelDownloader", "ModelsProgress"]


class ModelsProgress(BaseModel):
    phase: Literal["idle", "downloading", "checking", "done", "error"] = "idle"
    received: int = 0
    total: int = 0
    error: str | None = None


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

                if not fetch(
                    model.url, model.size, model.sha256, models.model_path(model), on_bytes, self._cancel.is_set
                ):
                    return
                before += model.size
            self.progress = ModelsProgress(phase="done", received=total, total=total)
        except DownloadError as e:
            self.progress = ModelsProgress(phase="error", total=total, error=str(e))
        except (NetworkError, OSError) as e:
            logger.warning("Téléchargement des outils de parallaxe : {}", e)
            self.progress = ModelsProgress(
                phase="error",
                total=total,
                error="Téléchargement impossible (connexion ?). Relancez-le, il reprendra où il en était.",
            )
