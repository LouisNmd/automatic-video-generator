from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from video_pipeline.config import Settings
from video_pipeline.script_models import Script, VisualPlan, visual_plan
from video_pipeline.visuals import (
    Candidate,
    CommonsProvider,
    EuropeanaProvider,
    LocProvider,
    MetProvider,
    SmithsonianProvider,
    VisualsFetcher,
    WikipediaProvider,
    scene_key,
)
from video_pipeline.visuals.ai_image import GeminiImageGenerator, build_prompt
from video_pipeline.visuals.judge import ImageScore, Judgement, VisualJudge
from video_pipeline.visuals.models import AI, ARCHIVE, REUSE, WEAK
from video_pipeline.visuals.providers import europeana_license

from .conftest import make_color_image, requires_ffmpeg

# ------------------------------------------------------------------ script


def test_old_scripts_get_a_visual_plan() -> None:
    old = {"text": "t", "visual_query": "old crown", "archive_query": "Edward VIII 1936"}
    plan = visual_plan(old)
    assert plan.queries == ["Edward VIII 1936", "old crown"] and plan.description == "old crown"
    script = Script.model_validate(
        {"title": "t", "hook": "h", "description": "d", "hashtags": [], "scenes": [{**old, "claims": []}]}
    )
    assert script.scenes[0].visual.queries == ["Edward VIII 1936", "old crown"]
    assert scene_key(old) == scene_key({"text": "autre", "visual": plan.model_dump()})


# ---------------------------------------------------------------- sources


def _commons_page(pageid: int, license_name: str, *, nonfree: bool = False, title: str = "") -> dict[str, Any]:
    meta = {
        "LicenseShortName": {"value": license_name},
        "Artist": {"value": '<a href="//x">Jean <b>Dupont</b></a>'},
        "AttributionRequired": {"value": "true" if "BY" in license_name else "false"},
        "DateTimeOriginal": {"value": "1936"},
    }
    if nonfree:
        meta["NonFree"] = {"value": "true"}
    return {
        "pageid": pageid,
        "index": pageid,
        "title": title or f"File:Image {pageid}.jpg",
        "imageinfo": [
            {
                "url": f"https://upload/{pageid}.jpg",
                "thumburl": f"https://upload/thumb/{pageid}.jpg/1600px-{pageid}.jpg",
                "thumbwidth": 1600,
                "thumbheight": 1100,
                "descriptionurl": f"https://commons/{pageid}",
                "mime": "image/jpeg",
                "extmetadata": meta,
            }
        ],
    }


def test_commons_keeps_only_free_licences() -> None:
    data = {
        "query": {
            "pages": [
                _commons_page(3, "CC BY-SA 4.0"),
                _commons_page(1, "Public domain"),
                _commons_page(2, "Fair use", nonfree=True),
                _commons_page(4, "CC BY-NC-ND"),  # not accepted: does not start with "cc by" + free
            ]
        }
    }
    candidates = CommonsProvider.parse(data)
    assert [c.source_id for c in candidates][:2] == ["1", "3"]
    assert candidates[0].author == "Jean Dupont" and candidates[0].title == "Image 1"
    assert candidates[1].attribution_required is True
    assert candidates[0].thumb_url.endswith("/480px-1.jpg")


def test_wikipedia_uses_the_article_images_main_image_first(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_get_json(url: str, params: dict[str, Any] | None = None, headers: Any = None) -> Any:
        params = params or {}
        if "wikipedia" in url:
            return {
                "query": {
                    "pages": [
                        {
                            "title": "Édouard VIII",
                            "pageimage": "Edward_VIII_1936.jpg",
                            "images": [
                                {"title": "Fichier:Signature Edward.svg"},
                                {"title": "Fichier:Fort Belvedere.jpg"},
                                {"title": "Fichier:Edward VIII 1936.jpg"},
                                {"title": "Fichier:Fair use poster.jpg"},
                            ],
                        }
                    ]
                }
            }
        assert params["titles"] == "File:Edward_VIII_1936.jpg|File:Fort_Belvedere.jpg|File:Fair_use_poster.jpg"
        return {
            "query": {
                "pages": [
                    _commons_page(20, "CC BY-SA 3.0", title="File:Fort Belvedere.jpg"),
                    {"title": "File:Fair use poster.jpg", "missing": True},
                    _commons_page(10, "Public domain", title="File:Edward VIII 1936.jpg"),
                ]
            }
        }

    monkeypatch.setattr("video_pipeline.visuals.providers.get_json", fake_get_json)
    settings = Settings()
    settings.visuals.wikipedia_languages = ["fr"]
    candidates = WikipediaProvider(settings).search("Édouard VIII")
    assert [c.source_id for c in candidates] == ["10", "20"]
    assert {c.source for c in candidates} == {"wikipedia"}


def test_loc_needs_no_known_restrictions_and_takes_the_largest_jpeg() -> None:
    data = {
        "results": [
            {
                "id": "http://www.loc.gov/item/1/",
                "title": "Restricted",
                "access_restricted": True,
                "image_url": ["https://tile/1.jpg#h=150&w=121"],
                "item": {},
            },
            {
                "id": "http://www.loc.gov/item/2014703618/",
                "title": "Prince of Wales on march",
                "date": "1910-01-01",
                "url": "https://www.loc.gov/item/2014703618/",
                "access_restricted": False,
                "contributor": ["bain"],
                "image_url": [
                    "https://tile/a_150px.jpg#h=109&w=150",
                    "https://tile/at.gif#h=109&w=150",
                    "https://tile/ar.jpg#h=467&w=640",
                    "https://tile/av.jpg#h=747&w=1024",
                ],
                "item": {"rights_advisory": "No known restrictions on publication."},
            },
            {
                "id": "http://www.loc.gov/item/3/",
                "title": "Unknown rights",
                "access_restricted": False,
                "image_url": ["https://tile/3v.jpg#h=747&w=1024"],
                "item": {"rights_advisory": "Rights status not evaluated."},
            },
        ]
    }
    [candidate] = LocProvider.parse(data)
    assert candidate.source_id == "2014703618" and candidate.date == "1910"
    assert candidate.download_url == "https://tile/av.jpg" and candidate.width == 1024
    assert candidate.thumb_url == "https://tile/ar.jpg"


def test_europeana_open_licences_only_and_bnf_left_out() -> None:
    assert europeana_license("http://creativecommons.org/publicdomain/mark/1.0/") == ("Public domain", False)
    assert europeana_license("http://creativecommons.org/licenses/by-sa/4.0/") == ("CC BY-SA 4.0", True)
    assert europeana_license("http://creativecommons.org/licenses/by-nc/4.0/") is None
    item = {
        "id": "/9/a",
        "title": ["Couronne"],
        "guid": "https://europeana/a",
        "year": ["1936"],
        "rights": ["http://creativecommons.org/publicdomain/zero/1.0/"],
        "edmIsShownBy": ["https://img/a.jpg"],
        "edmPreview": ["https://thumb/a"],
        "dataProvider": ["Rijksmuseum"],
    }
    data = {
        "items": [
            item,
            {**item, "id": "/9/b", "dataProvider": ["Bibliothèque nationale de France"]},
            {**item, "id": "/9/c", "rights": ["http://rightsstatements.org/vocab/InC/1.0/"]},
        ]
    }
    [candidate] = EuropeanaProvider.parse(data, ["Bibliothèque nationale de France"])
    assert candidate.source_id == "/9/a" and candidate.license == "CC0" and candidate.thumb_url == "https://thumb/a"


def test_europeana_without_key_is_skipped() -> None:
    assert EuropeanaProvider(Settings(europeana_api_key="")).search("crown") == []


def test_met_public_domain_objects_only() -> None:
    assert MetProvider.object_ids({"objectIDs": [3, 4]}) == [3, 4]
    assert MetProvider.object_ids({"objects": [{"objectID": 5}]}) == [5]
    obj = {
        "objectID": 5,
        "isPublicDomain": True,
        "primaryImage": "https://met/5.jpg",
        "primaryImageSmall": "https://met/5s.jpg",
        "title": "Crown",
        "objectDate": "1700",
    }
    candidate = MetProvider.parse_object(obj)
    assert candidate is not None and candidate.thumb_url == "https://met/5s.jpg"
    assert MetProvider.parse_object({**obj, "isPublicDomain": False}) is None


def test_smithsonian_cc0_media_only() -> None:
    def row(rid: str, access: str) -> dict[str, Any]:
        return {
            "id": rid,
            "content": {
                "descriptiveNonRepeating": {
                    "title": {"content": "Radio microphone"},
                    "record_link": f"https://si/{rid}",
                    "online_media": {
                        "media": [
                            {
                                "type": "Images",
                                "usage": {"access": access},
                                "content": f"https://ids.si.edu/ids/deliveryService?id={rid}",
                                "thumbnail": f"https://ids/{rid}/thumb",
                            }
                        ]
                    },
                },
                "indexedStructured": {"date": ["1930s"]},
            },
        }

    [candidate] = SmithsonianProvider.parse({"response": {"rows": [row("a", "CC0"), row("b", "Usage conditions")]}})
    assert candidate.download_url.endswith("id=a&max=1600") and candidate.date == "1930s"


# --------------------------------------------------------------- judge / ia


class FakeLLM:
    def __init__(self, answer: Judgement) -> None:
        self.answer = answer
        self.content: list[dict[str, Any]] = []

    def parse(self, system: str, user: Any, schema: type, **kwargs: Any) -> Any:
        self.content = user
        return self.answer


def test_judge_sends_images_and_clamps_scores(tmp_path: Path) -> None:
    thumb = tmp_path / "t.jpg"
    thumb.write_bytes(b"\xff\xd8\xff fake")
    llm = FakeLLM(
        Judgement(
            scores=[ImageScore(image=1, score=14, reason="exact"), ImageScore(image=3, score=-2, reason="hors sujet")]
        )
    )
    judge = VisualJudge(Settings(), llm=llm)  # type: ignore[arg-type]
    plan = VisualPlan(description="Edward VIII portrait", entities=["Edward VIII"], queries=[], era="1936")
    scores = judge.score("Edward devient roi.", plan, [("a", thumb), ("b", thumb), ("c", thumb)], ("avant", ""))
    assert scores == [(10, "exact"), (0, "non notée"), (0, "hors sujet")]
    assert sum(1 for block in llm.content if block["type"] == "image") == 3
    assert "Edward devient roi." in llm.content[0]["text"] and "avant" in llm.content[0]["text"]


def test_gemini_answer_parsing_and_prompt() -> None:
    data = {
        "candidates": [
            {"content": {"parts": [{"text": "ok"}, {"inlineData": {"mimeType": "image/png", "data": "aGVsbG8="}}]}}
        ]
    }
    assert GeminiImageGenerator.image_bytes(data) == b"hello"
    with pytest.raises(ValueError, match="SAFETY"):
        GeminiImageGenerator.image_bytes({"candidates": [{"finishReason": "SAFETY", "content": {"parts": []}}]})
    prompt = build_prompt(
        VisualPlan(description="Crowd outside Buckingham Palace", entities=[], queries=[], era="1936")
    )
    assert "1936" in prompt and "identifiable" in prompt


# ------------------------------------------------------------------ fetcher


def _cand(source: str, n: int) -> Candidate:
    return Candidate(
        source=source,
        source_id=str(n),
        download_url=f"https://img/{source}/{n}",
        page_url=f"https://page/{n}",
        width=2000,
        height=3000,
        title=f"{source} {n}",
        author="A",
        license="CC BY 4.0",
        attribution_required=True,
    )


class FakeProvider:
    def __init__(self, name: str, results: dict[str, list[Candidate]]) -> None:
        self.name = name
        self.results = results
        self.queries: list[str] = []

    def search(self, query: str) -> list[Candidate]:
        self.queries.append(query)
        if query == "boom":
            raise ConnectionError("down")
        return list(self.results.get(query, []))


class FakeJudge:
    """Archive scores come from the candidate titles ("commons 1"); reuse scores from ``reuse[scene text]``."""

    def __init__(self, scores: dict[str, int], reuse: dict[str, dict[int, int]]) -> None:
        self.scores = scores
        self.reuse = reuse
        self.calls: list[list[str]] = []

    def score(self, text: str, plan: VisualPlan, images: list[tuple[str, Path]], context: Any = None) -> Any:
        labels = [label for label, _ in images]
        self.calls.append(labels)
        results = []
        for label in labels:
            if label.startswith("image de la scène"):
                scene = int(label.split(" : ")[0].rsplit(" ", 1)[-1])
                results.append((self.reuse.get(text, {}).get(scene, 0), "reprise"))
            else:
                results.append((self.scores.get(label.split(" — ")[1], 0), f"r {label}"))
        return results


class FakeAI:
    available = True
    model = "fake-image"

    def __init__(self) -> None:
        self.calls: list[str] = []

    def generate(self, plan: VisualPlan, target: Path) -> Path:
        self.calls.append(plan.description)
        if "fail" in plan.description:
            raise ValueError("refused")
        return make_color_image(target, "purple", "540x960")


def _fake_fetch(url: str, target: Path) -> Path:
    colors = ["red", "green", "blue", "yellow", "white", "orange", "pink", "gray"]
    target.parent.mkdir(parents=True, exist_ok=True)
    return make_color_image(target.with_suffix(".jpg"), colors[sum(map(ord, url)) % len(colors)])


def _scene(text: str, query: str) -> dict[str, Any]:
    return {"text": text, "visual": {"description": query, "entities": [], "queries": [query], "era": ""}}


@pytest.fixture
def fetcher(monkeypatch: pytest.MonkeyPatch) -> tuple[VisualsFetcher, FakeJudge, FakeAI]:
    monkeypatch.setattr("video_pipeline.visuals.fetch_image", _fake_fetch)
    commons = FakeProvider(
        "commons",
        {
            "crown": [_cand("commons", 1), _cand("commons", 2)],
            "low": [_cand("commons", 3)],
            "lower": [_cand("commons", 4)],
            "fail": [_cand("commons", 5)],
        },
    )
    judge = FakeJudge(
        {"commons 1": 9, "commons 2": 7, "commons 3": 2, "commons 4": 1, "commons 5": 2},
        reuse={"Le choc.": {0: 5, 1: 8}},
    )
    ai = FakeAI()
    fetcher = VisualsFetcher(Settings(), providers={"commons": commons}, judge=judge, ai=ai)  # type: ignore[arg-type,dict-item]
    return fetcher, judge, ai


@requires_ffmpeg
def test_relevant_archive_then_nearby_crop_then_ai_then_weak(
    tmp_path: Path, fetcher: tuple[VisualsFetcher, FakeJudge, FakeAI]
) -> None:
    visuals, judge, ai = fetcher
    scenes = [
        _scene("Le roi.", "crown"),
        _scene("La couronne.", "crown"),
        _scene("Le choc.", "low"),
        _scene("La foule.", "lower"),
        _scene("Le refus.", "fail"),
    ]
    paths = visuals.fetch_for_scenes(scenes, tmp_path / "visuals")
    index = visuals.load_index(tmp_path / "visuals")

    assert [index[str(i)].kind for i in range(5)] == [ARCHIVE, ARCHIVE, REUSE, AI, WEAK]
    # The best image goes to scene 0, scene 1 gets the next one: never the same image twice.
    assert (index["0"].source_id, index["0"].score) == ("1", 9)
    assert index["1"].source_id == "2"
    assert index["2"].reused_from == 1 and index["2"].license == "CC BY 4.0"
    assert ai.calls == ["lower", "fail"]
    assert index["4"].source_id == "5" and index["4"].score == 2
    assert all(p.exists() for p in paths) and paths[3].suffix == ".png"
    assert index["0"].candidates[0].thumb.startswith("candidates/scene_00/")

    credits = (tmp_path / "credits.txt").read_text(encoding="utf-8")
    assert "Scène 2 : A, CC BY 4.0 — https://page/2 (image de la scène 1, recadrée)" in credits
    assert "Scène 3 : image générée par IA (fake-image)" in credits
    sheet = (tmp_path / "visuals" / "contact_sheet.html").read_text(encoding="utf-8")
    assert "Image IA" in sheet and "Peu pertinente" in sheet and "video-gen pick" in sheet
    assert "déjà en scène 0" in sheet  # scene 1 lists scene 0's image among its alternatives

    # Nothing changed: no new search.
    calls = len(judge.calls)
    visuals.fetch_for_scenes(scenes, tmp_path / "visuals")
    assert len(judge.calls) == calls


@requires_ffmpeg
def test_pick_an_alternative_and_regenerate_excludes_the_previous_image(
    tmp_path: Path, fetcher: tuple[VisualsFetcher, FakeJudge, FakeAI]
) -> None:
    visuals, _, _ = fetcher
    out = tmp_path / "visuals"
    scenes = [_scene("Le roi.", "crown")]
    visuals.fetch_for_scenes(scenes, out)
    visuals.pick(scenes, out, 0, "2")
    index = visuals.load_index(out)
    assert index["0"].source_id == "2" and len(index["0"].candidates) == 2
    with pytest.raises(ValueError, match="entre 1 et 2"):
        visuals.pick(scenes, out, 0, "7")

    visuals.fetch_for_scenes(scenes, out, force={0})
    index = visuals.load_index(out)
    assert index["0"].source_id == "1" and "commons:2" in index["0"].rejected
    # Edited by hand afterwards: the scene image survives a new visual plan.
    make_color_image(out / "scene_00.jpg", "black")
    visuals.fetch_for_scenes([_scene("Le roi.", "low")], out)
    assert visuals.load_index(out)["0"].kind == "manuel"


@requires_ffmpeg
def test_scene_without_any_image_is_reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("video_pipeline.visuals.fetch_image", _fake_fetch)
    settings = Settings()
    settings.visuals.judge = False
    settings.visuals.ai.enabled = False
    provider = FakeProvider("commons", {"crown": [_cand("commons", 1)]})
    visuals = VisualsFetcher(settings, providers={"commons": provider})  # type: ignore[dict-item]
    with pytest.raises(RuntimeError, match="scène 1"):
        visuals.fetch_for_scenes([_scene("a", "crown"), _scene("b", "boom")], tmp_path / "visuals")
    index = json.loads((tmp_path / "visuals" / "index.json").read_text(encoding="utf-8"))
    assert index["0"]["score"] is None and "1" not in index
