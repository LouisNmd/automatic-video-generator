"""Themes written, then read by a cold reader, and what the script receives (#438). No network."""

import json
from pathlib import Path
from typing import Any

from video_pipeline.app import store
from video_pipeline.core import run_state as rs
from video_pipeline.core.config import Settings
from video_pipeline.engines.script.script_generator import Idea, ScriptGenerator
from video_pipeline.engines.themes.theme_suggester import ThemeSuggester, load_themes

from .test_app_api import keychain, support  # noqa: F401


def theme(title: str, subject: str) -> dict[str, Any]:
    return {"title": title, "subject": subject, "angle": "Suivre le geste.", "context": "La scène se passe en mer."}


KING = theme("Le roi vaincu", "Un roi perd une bataille à cause d'un repas.")
SHIP = theme("Le navire oublié", "Des plongeurs trouvent un navire chargé de statues.")
CLOCK = theme("La cloche muette", "Une cloche fendue reste silencieuse pendant des années.")


def reading(i: int, verdict: str = "clair", **fixed: str) -> dict[str, Any]:
    empty = {"title": "", "subject": "", "angle": "", "context": ""}
    return {"id": i, "understood": "u", "problems": [], "verdict": verdict} | empty | fixed


class FakeLLM:
    def __init__(self, *answers: Any) -> None:
        self.answers, self.calls = list(answers), []

    def parse(self, system: str, user: str, schema: Any, **kwargs: Any) -> Any:
        self.calls.append((system, user))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return schema.model_validate(answer)


def suggest(tmp_path: Path, llm: FakeLLM, count: int = 3) -> Any:
    settings = Settings()
    settings.output_dir = tmp_path
    return ThemeSuggester(settings, llm).suggest(count)  # type: ignore[arg-type]


def test_two_calls_drop_the_ambiguous_and_refuse_a_reword_that_adds_a_fact(tmp_path: Path) -> None:
    llm = FakeLLM(
        {"themes": [KING, SHIP, CLOCK]},
        {
            "readings": [
                reading(0, "ecarte"),
                reading(1, "corrige", subject="Des plongeurs trouvent un navire en 1901."),
                reading(2),
            ]
        },
    )
    result = suggest(tmp_path, llm)
    assert len(llm.calls) == 2 and result.reviewed
    assert [t.title for t in result.themes] == ["La cloche muette"]
    writer, reader = llm.calls[0][0], llm.calls[1][0]
    assert "nom de travail" in writer and "Règles d'écriture" not in reader
    saved = load_themes(tmp_path)
    assert saved and saved.themes == result.themes


def test_a_failed_reading_keeps_the_themes_and_videos_already_made_are_not_proposed(tmp_path: Path) -> None:
    run = tmp_path / "20261201_000000_roi"
    run.mkdir()
    rs.RunState(topic=KING["subject"]).save(run)
    llm = FakeLLM({"themes": [KING, SHIP]}, RuntimeError("down"))
    result = suggest(tmp_path, llm)
    assert not result.reviewed and [t.title for t in result.themes] == ["Le navire oublié"]
    assert KING["subject"] in llm.calls[0][1]


def test_the_script_receives_separate_blocks_and_an_old_brief_is_unchanged() -> None:
    gen = ScriptGenerator(Settings(), llm=object())  # type: ignore[arg-type]
    prompt = gen._user_prompt("Le roi", idea=Idea("mon angle", "mon contexte", "awe"))
    for text in ("Angle à suivre :\nmon angle", "Contexte (non vérifié) :\nmon contexte", "émerveillement"):
        assert text in prompt
    assert gen._user_prompt("Le roi", "vieux", idea=Idea()) == gen._user_prompt("Le roi", "vieux")


def test_the_themes_model_moves_to_sonnet_once(support: Path) -> None:  # noqa: F811
    store.settings_path().parent.mkdir(parents=True, exist_ok=True)
    old = {"llm": {"suggest_model": "claude-haiku-5-5"}}
    store.settings_path().write_text(json.dumps(old), encoding="utf-8")
    store.migrate_settings()
    assert store.stored_settings_data()["llm"]["suggest_model"] == "claude-sonnet-5-6"
    store.settings_path().write_text(json.dumps(old), encoding="utf-8")
    store.migrate_settings()
    assert store.stored_settings_data() == old
