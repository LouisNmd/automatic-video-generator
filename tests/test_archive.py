"""Archive pictures from Wikimedia Commons (#305). No network: the API answers are frozen in ``fixtures/commons``."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from video_pipeline.app.run_detail import build_detail
from video_pipeline.app.server import AppContext
from video_pipeline.connectors import wikimedia as commons
from video_pipeline.core import run_state as rs
from video_pipeline.core.clip_index import ClipsIndex
from video_pipeline.core.config import Settings
from video_pipeline.core.scene2d_choices import choice_of
from video_pipeline.engines.clips.generator import ClipGenerator
from video_pipeline.engines.images.archive import actions, records
from video_pipeline.engines.images.visuals import KeyframeGenerator
from video_pipeline.engines.publishing.base import PostContent

from .test_app_actions import app  # noqa: F401
from .test_app_api import keychain, support  # noqa: F401
from .test_run_page import full_run

ANSWER = json.loads((Path(__file__).parent / "fixtures" / "commons" / "search.json").read_text(encoding="utf-8"))
ALL = list(commons.FAMILIES)


class _Response:
    status_code = 200
    headers: dict[str, str] = {}  # noqa: RUF012

    def __init__(self, data: dict[str, Any] | None = None, body: bytes = b"") -> None:
        self.data, self.body = data, body

    def raise_for_status(self) -> None:
        pass

    def json(self) -> dict[str, Any]:
        assert self.data is not None
        return self.data

    def iter_content(self, size: int) -> list[bytes]:
        return [self.body]

    def __enter__(self) -> _Response:
        return self

    def __exit__(self, *args: object) -> None:
        pass


@pytest.fixture
def commons_api(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []

    def get(url: str, **kwargs: Any) -> _Response:
        calls.append(url)
        assert "github.com/LouisNmd" in kwargs["headers"]["User-Agent"]
        if url != commons.API:
            return _Response(body=b"\xff\xd8\xff archive " + url.encode())
        params = kwargs["params"]
        assert params["iiurlwidth"] == 500  # a standard thumbnail width
        if "titles" not in params:
            return _Response(ANSWER)
        found = [p for p in ANSWER["query"]["pages"] if p["title"] == params["titles"]]
        return _Response({"query": {"pages": found or [{"missing": True}]}})

    monkeypatch.setattr(commons.requests, "get", get)
    return calls


def test_only_the_accepted_licences_and_usable_files_are_kept(commons_api: list[str]) -> None:
    found = commons.search("pont", ALL)
    assert [p.title for p in found] == ["Pont by sa", "Pont pd", "Pont cc0", "Pont by"]
    assert found[0].author == "Jean Durand" and found[1].author == commons.UNKNOWN_AUTHOR
    assert [p.title for p in commons.search("pont", ["cc0"])] == ["Pont cc0"]
    for name in ("Pont_nc", "Pont_petit", "Pont_personne", "Pont_anonyme_by"):
        with pytest.raises(commons.ArchiveError):
            commons.picture(f"File:{name}.jpg", ALL)


def _enabled(limit: int = 1) -> Settings:
    return Settings.model_validate({"archive": {"enabled": True, "max_per_video": limit}})


def test_using_an_archive_keeps_the_old_image_credits_it_and_stops_the_engines(
    commons_api: list[str], tmp_path: Path
) -> None:
    run = full_run(tmp_path)
    old = (run / "visuals" / "scene_00.png").read_bytes()
    ClipGenerator.set_selection(run / rs.CLIPS_DIR, [0, 1], 2)
    actions.use(run, _enabled(), 0, "File:Pont_by_sa.jpg")

    kept = [p.read_bytes() for p in (run / "visuals" / "_remplacées").rglob("*.png")]
    assert old in kept
    assert records.active(run)[0].license == "CC BY-SA 4.0"
    credit = records.credits(run)[0]
    assert "Jean Durand, CC BY-SA 4.0, Wikimedia Commons" in credit
    assert credit in (run / "credits.txt").read_text(encoding="utf-8")
    assert choice_of(run / rs.VISUALS_DIR, 0).mode == "still"
    assert ClipGenerator.selection(run / rs.CLIPS_DIR) == [1]
    assert 0 not in ClipGenerator._chosen(ClipsIndex(), 2, run / rs.CLIPS_DIR)
    index = KeyframeGenerator.load_index(run / rs.VISUALS_DIR)
    assert index.scenes["0"].kind == "manuel"  # a resume keeps it: nothing is drawn, nothing is paid

    with pytest.raises(ValueError, match="au plus 1"):
        actions.use(run, _enabled(), 1, "File:Pont_cc0.jpg")

    actions.remove(run, 0)
    assert records.active(run) == {} and "Image d'archive" not in (run / "credits.txt").read_text(encoding="utf-8")
    assert list((run / "visuals" / "_remplacées").rglob("*.jpg"))  # the picture itself is kept
    assert choice_of(run / rs.VISUALS_DIR, 0).mode is None


def test_the_caption_carries_the_credit(
    commons_api: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = full_run(tmp_path)
    actions.use(run, _enabled(), 0, "File:Pont_cc0.jpg")  # even a licence that asks for nothing
    (run / rs.FINAL).write_bytes(b"video")
    monkeypatch.setattr("video_pipeline.engines.publishing.base.probe_duration", lambda path: 40.0)
    assert "Image d'archive : « Pont cc0 », Jean Durand, CC0" in PostContent.from_run(run).caption


def test_the_app_searches_only_when_enabled(
    commons_api: list[str],
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _, workdir = app
    run = full_run(workdir / "output")
    base = f"/api/runs/{run.name}/scenes/0/archive"
    assert http.get(f"{base}?query=pont").status_code == 422
    assert commons_api == []
    http.put("/api/settings", json={"values": {"archive": {"enabled": True}, "use_elevenlabs": False}})
    assert len(http.get(f"{base}?query=pont").json()["pictures"]) == 4
    assert http.put(base, json={"title": "File:Pont_nc.jpg"}).status_code == 422
    assert http.put(base, json={"title": "File:Pont_by_sa.jpg"}).status_code == 200
    detail = http.get(f"/api/runs/{run.name}").json()
    assert detail["archive_enabled"] and detail["scenes"][0]["archive"]["author"] == "Jean Durand"
    refused = http.post(f"{base}/queries", json={})
    assert refused.status_code == 409 and refused.json()["plan"]["usd_high"] < 0.01
    assert http.delete(base).status_code == 200


def _overloaded(monkeypatch: pytest.MonkeyPatch, answers: list[_Response]) -> tuple[list[str], list[float]]:
    calls: list[str] = []
    waits: list[float] = []

    def get(url: str, **kwargs: Any) -> _Response:
        calls.append(url)
        return answers.pop(0) if len(answers) > 1 else answers[0]

    monkeypatch.setattr(commons.requests, "get", get)
    monkeypatch.setattr(commons.time, "sleep", waits.append)
    return calls, waits


def _error(code: str) -> _Response:
    return _Response({"error": {"code": code}})


def _status(status: int, retry_after: str = "") -> _Response:
    response = _Response()
    response.status_code = status
    response.headers = {"Retry-After": retry_after}
    return response


@pytest.mark.parametrize("first", [_error("cirrussearch-too-busy-error"), _error("maxlag"), _status(503)])
def test_a_passing_overload_is_tried_again(monkeypatch: pytest.MonkeyPatch, first: _Response) -> None:
    calls, waits = _overloaded(monkeypatch, [first, _Response(ANSWER)])
    assert commons.search("pont", ALL)
    assert len(calls) == 2 and waits == [2.0]


def test_an_overload_that_lasts_is_three_calls_and_a_clear_message(monkeypatch: pytest.MonkeyPatch) -> None:
    calls, waits = _overloaded(monkeypatch, [_error("cirrussearch-too-busy-error")])
    with pytest.raises(commons.ArchiveBusyError) as failure:
        commons.search("pont", ALL)
    assert len(calls) == 3 and waits == [2.0, 5.0]
    assert str(failure.value) == commons.BUSY and "cirrus" not in str(failure.value)


def test_the_asked_wait_is_followed_unless_it_is_long(monkeypatch: pytest.MonkeyPatch) -> None:
    calls, waits = _overloaded(monkeypatch, [_status(429, "4"), _Response(ANSWER)])
    commons.search("pont", ALL)
    assert waits == [4.0]
    calls, waits = _overloaded(monkeypatch, [_status(429, "600")])
    with pytest.raises(commons.ArchiveBusyError):
        commons.search("pont", ALL)
    assert len(calls) == 1 and waits == []


def test_another_error_is_not_tried_again(monkeypatch: pytest.MonkeyPatch) -> None:
    calls, _ = _overloaded(monkeypatch, [_error("badvalue")])
    with pytest.raises(commons.ArchiveError, match="badvalue"):
        commons.search("pont", ALL)
    assert len(calls) == 1


def test_a_pasted_address_names_the_file() -> None:
    page = "https://commons.wikimedia.org/wiki/File:Pont_%C3%A9t%C3%A9.jpg"
    assert commons.title_in(page) == "File:Pont_été.jpg"
    assert commons.title_in("commons.wikimedia.org/wiki/File:Pont.jpg") == "File:Pont.jpg"
    assert commons.title_in("file:Le pont.jpg") == "File:Le pont.jpg"
    assert commons.title_in("le pont de Londres : 1890") is None
    for other in (
        "https://example.org/wiki/File:Pont.jpg",
        "https://commons.wikimedia.org/wiki/Category:Ponts",
        "https://upload.wikimedia.org/wikipedia/commons/a/ab/Pont.jpg",
        "File:a.jpg|b.jpg",
    ):
        with pytest.raises(commons.ArchiveError, match="Adresse non reconnue"):
            commons.title_in(other)


def test_the_page_says_which_scene_shows_an_archive_and_when(commons_api: list[str], tmp_path: Path) -> None:
    run = full_run(tmp_path)
    settings = _enabled()
    actions.use(run, settings, 1, "File:Pont_by_sa.jpg")
    detail = build_detail(run, settings)
    assert [use.scene for use in detail.archive_uses] == [1] and " à " in detail.archive_uses[0].times
    assert detail.archive_blockers == [1]
    assert build_detail(run, _enabled(2)).archive_blockers == []
    actions.remove(run, 1)
    assert build_detail(run, settings).archive_uses == []


def test_the_times_of_a_scene() -> None:
    assert records.shown_at({"start": 78.4, "duration": 5.0}) == "1:18 à 1:23"
    assert records.shown_at(None) == ""


def test_activate_turns_the_setting_on_and_keeps_the_others(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _, _ = app
    assert http.put("/api/settings/archive").status_code == 200
    values = http.get("/api/settings").json()["values"]
    assert values["archive"]["enabled"] is True and values["use_elevenlabs"] is False
