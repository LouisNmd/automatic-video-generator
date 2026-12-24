"""The English fields of a script are written in French and translated on save (#466)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from video_pipeline.app.server import AppContext
from video_pipeline.connectors.claude import LLMClient
from video_pipeline.connectors.translation import to_english
from video_pipeline.core import run_state as rs
from video_pipeline.core.config import Settings
from video_pipeline.core.french_texts import french_of, keep_french, written_french
from video_pipeline.core.script_models import Script

from .test_app_actions import app, wait  # noqa: F401
from .test_app_api import keychain, support  # noqa: F401
from .test_run_page import full_run


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Claude faked: « EN <text> » for each field asked, in the answer model of the call."""
    calls: list[str] = []

    def parse(self: LLMClient, system: str, user: str, answer: type[Any], **kwargs: Any) -> Any:
        calls.append(user)
        lines = [line for line in user.splitlines()[1:] if line.startswith("[")]
        fields = [line[1:].split("] ", 1) for line in lines]
        return answer(fields=[{"id": name, "text": f"EN {text}"} for name, text in fields])

    monkeypatch.setattr(LLMClient, "parse", parse)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    return calls


def _video(app: tuple[TestClient, AppContext, Path], keychain: Any) -> tuple[TestClient, str, Path]:  # noqa: F811
    http, _, workdir = app
    run = full_run(workdir / "output")
    http.put("/api/keys/ANTHROPIC_API_KEY", json={"value": "test"})
    return http, f"/api/runs/{run.name}", run


def _script(run: Path) -> dict[str, Any]:
    return json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))


def test_a_french_text_is_saved_in_english_and_stays_french(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
    keychain: Any,  # noqa: F811
    asked: list[str],
) -> None:
    http, url, run = _video(app, keychain)
    french = "Alpes françaises, hiver 1963"

    assert http.put(f"{url}/script", json={"setting_fr": french}).status_code == 200

    assert _script(run)["setting"] == f"EN {french}"
    assert http.get(url).json()["setting_fr"] == french
    assert len(asked) == 1
    # Saved again unchanged, and the palette alone: nothing is asked, the English does not move.
    assert http.put(f"{url}/script", json={"setting_fr": french, "palette": "cold"}).status_code == 200
    assert len(asked) == 1
    assert _script(run)["setting"] == f"EN {french}"


def test_the_redraw_estimate_is_computed_without_translating(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
    keychain: Any,  # noqa: F811
    asked: list[str],
) -> None:
    http, url, run = _video(app, keychain)
    before = (run / rs.SCRIPT).read_bytes()

    typed = http.post(f"{url}/script/redraw-plan", json={"setting_fr": "Paris, 1900"}).json()

    assert typed == http.post(f"{url}/script/redraw-plan", json={"setting": "Paris, 1900"}).json()
    assert asked == []
    assert (run / rs.SCRIPT).read_bytes() == before


def test_a_failed_translation_saves_nothing(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
    keychain: Any,  # noqa: F811
    asked: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    http, url, run = _video(app, keychain)
    before = (run / rs.SCRIPT).read_bytes()

    def broken(self: LLMClient, *args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("hors ligne")

    monkeypatch.setattr(LLMClient, "parse", broken)

    answer = http.put(f"{url}/script", json={"setting_fr": "Paris", "palette": "cold"})

    assert answer.status_code == 502
    assert "Rien n'a été enregistré" in answer.json()["detail"]
    assert (run / rs.SCRIPT).read_bytes() == before


def test_translating_a_video_made_before_leaves_the_script(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
    keychain: Any,  # noqa: F811
    asked: list[str],
) -> None:
    http, url, run = _video(app, keychain)
    before = (run / rs.SCRIPT).read_bytes()
    assert http.get(url).json()["setting_fr"] is None
    assert asked == []  # opening the page calls nothing

    fields = ["setting", "look:roi"]
    assert http.post(f"{url}/script/french", json={"fields": fields}).status_code == 200
    assert http.post(f"{url}/script/french", json={"fields": fields}).status_code == 200

    assert len(asked) == 1
    assert (run / rs.SCRIPT).read_bytes() == before
    assert http.get(url).json()["cast"][0]["look_fr"].startswith("EN ")
    assert http.post(f"{url}/script/french", json={"fields": ["look:personne"]}).status_code == 422


@pytest.mark.parametrize(
    ("french", "english", "accepted"),
    [
        ("Alpes, hiver 1963", "Alps, winter 1963", True),
        ("Une foule de 1 500 soldats", "A crowd of 1,500 soldiers", True),
        ("Les années 60", "The 1960s", True),
        ("XIXe siècle, 3 bateaux", "19th century, three boats", True),
        ("Alpes, hiver 1963", "Alps, winter", False),
    ],
)
def test_the_numbers_typed_must_be_in_the_english(
    monkeypatch: pytest.MonkeyPatch, french: str, english: str, accepted: bool
) -> None:
    calls: list[str] = []

    def parse(self: LLMClient, system: str, user: str, answer: type[Any], **kwargs: Any) -> Any:
        calls.append(user)
        return answer(fields=[{"id": "setting", "text": english}])

    monkeypatch.setattr(LLMClient, "parse", parse)
    settings = Settings()
    llm = LLMClient.__new__(LLMClient)

    if accepted:
        assert to_english(llm, settings, {"setting": french}) == {"setting": english}
        assert len(calls) == 1
    else:
        with pytest.raises(RuntimeError, match="1963"):
            to_english(llm, settings, {"setting": french})
        assert len(calls) == 2  # tried once more


def test_the_french_claude_writes_with_the_script_is_kept_beside_it(tmp_path: Path) -> None:
    script = Script.model_validate(
        {
            "title": "t",
            "hook": "h",
            "setting": "Paris",
            "setting_fr": "Paris, la nuit",
            "palette": "warm",
            "cast": [{"id": "a", "name": "A", "real_person": False, "look": "A man", "look_fr": "Un homme"}],
            "scenes": [],
            "description": "d",
            "hashtags": [],
        }
    )

    assert "_fr" not in script.model_dump_json()  # never in script.json
    keep_french(tmp_path, written_french(script))

    assert french_of(tmp_path, "A man") == "Un homme"
    assert french_of(tmp_path, "Paris") == "Paris, la nuit"
    assert french_of(tmp_path, "A tall man") is None  # edited by hand: the old French is gone


def test_a_music_suggestion_is_sent_in_english_without_any_call(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
    keychain: Any,  # noqa: F811
    asked: list[str],
) -> None:
    http, ctx, _ = app
    http.put("/api/keys/ELEVENLABS_API_KEY", json={"value": "test"})
    http.put("/api/keys/ANTHROPIC_API_KEY", json={"value": "test"})
    library = http.get("/api/music/generated").json()

    for prompt, sent in (
        (library["prompts"]["Mystère"], library["prompts_sent"]["Mystère"]),
        ("Une valse", "EN Une valse"),
    ):
        job = http.post("/api/music/generated/generate", json={"prompt": prompt, "seconds": 30, "confirmed": True})
        assert job.status_code == 200, job.text
        assert sent in ctx.jobs.get(job.json()["id"]).command
        wait(ctx, job.json()["id"])
    assert len(asked) == 1
