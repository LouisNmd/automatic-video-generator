"""Routes of the parallax models (#422). Nothing (address, path) comes from the front; a download only starts here."""

from __future__ import annotations

from fastapi import FastAPI
from pydantic import BaseModel

from ..models_download import ModelDownloader, ModelsProgress


class ModelsView(BaseModel):
    ready: bool
    #: Bytes still to download.
    missing: int
    progress: ModelsProgress


def register(app: FastAPI, downloader: ModelDownloader) -> None:
    def view() -> ModelsView:
        missing = downloader.missing()
        return ModelsView(ready=not missing, missing=sum(m.size for m in missing), progress=downloader.progress)

    @app.get("/api/models", response_model=ModelsView)
    def get_models() -> ModelsView:
        return view()

    @app.post("/api/models/download", response_model=ModelsView)
    def download() -> ModelsView:
        downloader.start()
        return view()

    @app.post("/api/models/cancel", response_model=ModelsView)
    def cancel() -> ModelsView:
        downloader.cancel()
        return view()
