from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from video_pipeline.config import Settings
from video_pipeline.visuals import Candidate, CommonsProvider, PixabayProvider, VisualsFetcher, shorten_query

from .conftest import make_color_image, requires_ffmpeg


def _page(pageid: int, license_name: str, *, nonfree: bool = False, mime: str = "image/jpeg") -> dict[str, Any]:
    meta = {
        "LicenseShortName": {"value": license_name},
        "Artist": {"value": '<a href="//x">Jean <b>Dupont</b></a>'},
        "AttributionRequired": {"value": "true" if "BY" in license_name else "false"},
    }
    if nonfree:
        meta["NonFree"] = {"value": "true"}
    return {
        "pageid": pageid,
        "index": pageid,
        "imageinfo": [
            {
                "url": f"https://upload/{pageid}.jpg",
                "thumburl": f"https://upload/thumb/{pageid}.jpg",
                "thumbwidth": 1600,
                "thumbheight": 1100,
                "descriptionurl": f"https://commons/{pageid}",
                "mime": mime,
                "extmetadata": meta,
            }
        ],
    }


def test_commons_keeps_only_free_licences() -> None:
    data = {
        "query": {
            "pages": [
                _page(3, "CC BY-SA 4.0"),
                _page(1, "Public domain"),
                _page(2, "Fair use", nonfree=True),
                _page(4, "All rights reserved"),
                _page(5, "CC0", mime="image/tiff"),
            ]
        }
    }
    candidates = CommonsProvider.parse(data)
    assert [c.source_id for c in candidates] == ["1", "3"]
    assert candidates[0].author == "Jean Dupont"
    assert candidates[1].attribution_required is True
    assert candidates[0].download_url.endswith("thumb/1.jpg")


def test_archive_query_is_tried_first_then_stock_then_fallbacks() -> None:
    fetcher = VisualsFetcher(Settings())
    plan = fetcher.attempts({"visual_query": "old royal crown velvet", "archive_query": "Edward VIII 1936"})
    assert plan == [
        ("commons", "Edward VIII 1936"),
        ("pixabay", "old royal crown velvet"),
        ("pixabay", "old royal crown"),
        ("commons", "old royal crown velvet"),
    ]
    assert fetcher.attempts({"visual_query": "crown"}) == [("pixabay", "crown"), ("commons", "crown")]
    assert shorten_query("a b") is None


def _pixabay_answer() -> dict[str, Any]:
    return {
        "hits": [
            {
                "id": 7,
                "pageURL": "https://pixabay.com/photos/crown-7/",
                "largeImageURL": "https://cdn.pixabay.com/photo/crown_1280.jpg",
                "imageWidth": 4000,
                "imageHeight": 6000,
                "user": "Jane",
            },
            {"id": 8, "webformatURL": "https://cdn.pixabay.com/photo/b_640.jpg", "imageWidth": 640, "imageHeight": 480},
            {"id": 9},
        ]
    }


def test_pixabay_parse_caps_size_and_skips_hits_without_url() -> None:
    candidates = PixabayProvider.parse(_pixabay_answer())
    assert [c.source_id for c in candidates] == ["7", "8"]
    assert (candidates[0].width, candidates[0].height) == (853, 1280)  # downloaded file is capped at 1280 px
    assert candidates[0].author == "Jane" and candidates[0].license == "Pixabay Content License"
    assert candidates[0].attribution_required is False


def test_pixabay_without_key_is_skipped(tmp_path: Path) -> None:
    settings = Settings(pixabay_api_key="")
    assert PixabayProvider(settings, tmp_path / "c.json").search("crown") == []


def test_pixabay_caches_answers_for_24h(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import time

    calls: list[dict[str, Any]] = []

    class Resp:
        def raise_for_status(self) -> None: ...

        def json(self) -> dict[str, Any]:
            return _pixabay_answer()

    def fake_get(url: str, params: dict[str, str], **kwargs: Any) -> Resp:
        calls.append(params)
        return Resp()

    monkeypatch.setattr("video_pipeline.visuals.requests.get", fake_get)
    provider = PixabayProvider(Settings(pixabay_api_key="k"), tmp_path / "cache.json")

    assert len(provider.search("Old Crown")) == 2
    assert len(provider.search("old crown")) == 2  # same query, case-insensitive: served from cache
    assert len(calls) == 1
    assert calls[0]["orientation"] == "vertical" and calls[0]["key"] == "k" and calls[0]["image_type"] == "photo"

    real_time = time.time
    monkeypatch.setattr("video_pipeline.visuals.time.time", lambda: real_time() + 25 * 3600)
    provider.search("old crown")
    assert len(calls) == 2  # cache expired


class FakeProvider:
    def __init__(self, name: str, results: dict[str, list[Candidate]]) -> None:
        self.name = name
        self.results = results
        self.queries: list[str] = []

    def search(self, query: str) -> list[Candidate]:
        self.queries.append(query)
        if query == "boom":
            raise ConnectionError("down")
        return self.results.get(query, [])


def _candidate(source: str, n: int) -> Candidate:
    return Candidate(
        source=source,
        source_id=str(n),
        download_url=f"https://img/{n}",
        page_url=f"https://page/{n}",
        width=2000,
        height=3000,
        author="A",
        license="CC BY 4.0",
        attribution_required=True,
    )


@requires_ffmpeg
def test_fallback_dedup_and_credits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fetcher = VisualsFetcher(Settings())
    pixabay = FakeProvider("pixabay", {"crown": [_candidate("pixabay", 1), _candidate("pixabay", 2)]})
    commons = FakeProvider("commons", {"Edward VIII": [_candidate("commons", 9)]})
    fetcher.providers = {"pixabay": pixabay, "commons": commons}

    def fake_download(self: VisualsFetcher, candidate: Candidate, out: Path, index: int) -> Any:
        from video_pipeline.visuals import VisualEntry, _sha256

        path = make_color_image(out / f"scene_{index:02d}.jpg", "red")
        return VisualEntry(
            query="",
            file=path.name,
            source=candidate.source,
            source_id=candidate.source_id,
            source_url=candidate.page_url,
            author=candidate.author,
            license=candidate.license,
            sha256=_sha256(path),
        )

    monkeypatch.setattr(VisualsFetcher, "_download", fake_download)
    scenes = [
        {"visual_query": "crown", "archive_query": "Edward VIII"},
        {"visual_query": "crown"},
        {"visual_query": "crown"},
        {"visual_query": "boom"},
    ]
    with pytest.raises(RuntimeError, match="scène 3"):
        fetcher.fetch_for_scenes(scenes, tmp_path / "visuals")

    index = fetcher._load_index(tmp_path / "visuals")
    assert index["0"].source == "commons"
    # Scenes 1 and 2 share a query but never the same photo.
    assert {index["1"].source_id, index["2"].source_id} == {"1", "2"}
    credits = (tmp_path / "credits.txt").read_text(encoding="utf-8")
    assert "Scène 0 : A, CC BY 4.0 — https://page/9" in credits
