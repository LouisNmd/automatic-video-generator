"""The download of the parallax models (#422), without network."""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import requests

from tests.test_app_actions import keychain  # noqa: F401
from video_pipeline.app import models_download
from video_pipeline.core import local_models as model

DATA = bytes(range(256)) * 20
URL = "https://github.com/owner/repo/releases/download/v1/m.onnx"


class Answer:
    def __init__(self, status: int, body: bytes = b"", location: str = "", cut: int | None = None) -> None:
        self.status_code, self.body, self.headers, self.cut = status, body, {"location": location}, cut

    def raise_for_status(self) -> None:
        pass

    def close(self) -> None:
        pass

    def __enter__(self) -> Answer:
        return self

    def __exit__(self, *_: object) -> None:
        pass

    def iter_content(self, _: int) -> Iterator[bytes]:
        sent = self.body if self.cut is None else self.body[: self.cut]
        for start in range(0, len(sent), 1000):
            yield sent[start : start + 1000]


@pytest.fixture
def one(monkeypatch: pytest.MonkeyPatch) -> model.Model:
    fake = model.Model("m.onnx", URL, hashlib.sha256(DATA).hexdigest(), len(DATA))
    monkeypatch.setattr(model, "MODELS", (fake,))
    return fake


def serve(monkeypatch: pytest.MonkeyPatch, data: bytes = DATA, cut: int | None = None) -> list[dict[str, Any]]:
    asked: list[dict[str, Any]] = []

    def get(url: str, headers: dict[str, str], **kwargs: Any) -> Answer:
        assert kwargs["allow_redirects"] is False
        asked.append(headers)
        if url == URL:
            return Answer(302, location="https://release-assets.githubusercontent.com/file")
        start = int(headers.get("Range", "bytes=0-")[6:-1])
        return Answer(206 if start else 200, data[start:], cut=cut)

    monkeypatch.setattr(requests, "get", get)
    return asked


def download() -> models_download.ModelsProgress:
    downloader = models_download.ModelDownloader()
    downloader.start()
    return downloader.wait()


def test_downloads_into_application_support_and_only_once(one: model.Model, monkeypatch: pytest.MonkeyPatch) -> None:
    asked = serve(monkeypatch)
    assert download().phase == "done" and model.model_path(one).read_bytes() == DATA
    assert model.model_path(one).parent.name == "modeles" and model.models_available()
    count = len(asked)
    assert download().phase == "done" and len(asked) == count


def test_a_cut_is_resumed(one: model.Model, monkeypatch: pytest.MonkeyPatch) -> None:
    serve(monkeypatch, cut=2000)
    assert "reprendra" in (download().error or "") and not model.models_available()
    asked = serve(monkeypatch)
    assert download().phase == "done" and model.model_path(one).read_bytes() == DATA
    assert asked[-1]["Range"] == "bytes=2000-"


def test_a_wrong_file_is_erased(one: model.Model, monkeypatch: pytest.MonkeyPatch) -> None:
    serve(monkeypatch, data=DATA[::-1])
    assert download().phase == "error"
    assert not list(model.models_dir().iterdir())


def test_offline_and_foreign_redirects_are_said(one: model.Model, monkeypatch: pytest.MonkeyPatch) -> None:
    def offline(*_: Any, **__: Any) -> None:
        raise requests.ConnectionError

    monkeypatch.setattr(requests, "get", offline)
    assert "connexion" in (download().error or "")
    monkeypatch.setattr(requests, "get", lambda *_, **__: Answer(302, location="https://example.org/x"))
    assert "refusée" in (download().error or "")


def test_nothing_starts_by_itself(app_client: Any, one: model.Model, monkeypatch: pytest.MonkeyPatch) -> None:
    asked = serve(monkeypatch)
    body = app_client.get("/api/models").json()
    assert body["ready"] is False and body["missing"] == len(DATA) and not asked
    app_client.post("/api/models/download")
    app_client.app.state.models.wait()
    assert app_client.get("/api/models").json()["ready"] is True


@pytest.fixture
def app_client(tmp_path: Path, keychain: Any) -> Iterator[Any]:  # noqa: F811
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from video_pipeline.app.server import TOKEN_HEADER, AppContext, create_app

    ctx = AppContext(token="t", frontend=tmp_path / "dist")
    with TestClient(create_app(ctx), base_url="http://127.0.0.1:8765") as client:
        client.headers[TOKEN_HEADER] = "t"
        yield client
