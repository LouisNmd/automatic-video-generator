from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from video_pipeline.config import Settings
from video_pipeline.visuals import Candidate, CommonsProvider, VisualsFetcher, shorten_query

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
        ("pexels", "old royal crown velvet"),
        ("pexels", "old royal crown"),
        ("commons", "old royal crown velvet"),
    ]
    assert fetcher.attempts({"visual_query": "crown"}) == [("pexels", "crown"), ("commons", "crown")]
    assert shorten_query("a b") is None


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
    pexels = FakeProvider("pexels", {"crown": [_candidate("pexels", 1), _candidate("pexels", 2)]})
    commons = FakeProvider("commons", {"Edward VIII": [_candidate("commons", 9)]})
    fetcher.providers = {"pexels": pexels, "commons": commons}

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
