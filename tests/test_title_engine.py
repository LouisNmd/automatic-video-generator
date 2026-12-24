import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

from video_pipeline.core.config import Settings
from video_pipeline.core.script_models import Script
from video_pipeline.engines.titles import title_engine as te

ROOT = Path(__file__).resolve().parents[1]
STORY = [
    "Personne ne connaissait ce secret du port.",
    "Des plongeurs remontent quatre-vingt-deux morceaux d'un bloc vieux de deux mille ans.",
    "C'était une machine qui calculait le ciel.",
]


def _script() -> Script:
    raw = json.loads((ROOT / "examples/script_example.json").read_text(encoding="utf-8"))
    base = raw["scenes"][0]
    raw["scenes"] = [
        {**base, "text": t, "beat": b, "claims": []} for t, b in zip(STORY, ("hook", "turn", "payoff"), strict=True)
    ]
    return Script.model_validate(raw)


def _pair(title: str, thumbnail: str, scene: int = 1, passage: str = "Des plongeurs remontent") -> te.Candidate:
    return te.Candidate(title=title, thumbnail=thumbnail, angle="gesture", scene=scene, passage=passage)


def _problems(title: str, thumbnail: str, **kw: Any) -> str:
    return " ; ".join(te.filter_problems(_pair(title, thumbnail, **kw), _script(), None, []))


def test_numbers_may_be_written_in_digits() -> None:
    assert _problems("Le bloc repêché par des plongeurs", "2 000 ans d'oubli") == ""
    assert _problems("Le bloc repêché par des plongeurs", "82 morceaux") == ""


@pytest.mark.parametrize(
    ("title", "thumbnail", "reason"),
    [
        ("Un bloc" + " très" * 14, "Deux mille ans", "maximum 60"),
        ("Le bloc repêché", "Oublié", "il en faut"),
        ("Le bloc repêché", "Oublié au fond.", "point final"),
        ("Le bloc repêché 😨", "Oublié au fond", "emoji"),
        ("Le bloc REPÊCHÉ", "Oublié au fond", "capitales"),
        ("Le bloc repêché", "Trois cents morceaux", "absent du script"),
        ("Le bloc de Newton", "Oublié au fond", "absent du script"),
        ("Le bloc repêché : incroyable", "Oublié au fond", "annonce"),
        ("Une machine qui calculait le ciel", "Oublié au fond", "chute"),
        ("Le bloc repêché", "Le bloc repêché", "répète"),
    ],
)
def test_free_filters(title: str, thumbnail: str, reason: str) -> None:
    assert reason in _problems(title, thumbnail)


class FakeLLM:
    def __init__(self, fail: type | None = None) -> None:
        self.fail = fail
        self.prompts: dict[type, str] = {}

    def parse(self, system: str, user: str, schema: type, **_: Any) -> Any:
        self.prompts[schema] = f"{system}\n{user}"
        if schema is self.fail:
            raise RuntimeError("panne")
        if schema is te.CandidateBatch:
            return te.CandidateBatch(pairs=[_pair("Le bloc repêché au fond", "Une machine oubliée")])
        if schema is te.ColdBatch:
            return te.ColdBatch(
                readings=[
                    te.ColdReading(
                        id=0,
                        title_meaning="x",
                        title_obscure="",
                        title_natural=True,
                        thumbnail_meaning="x",
                        thumbnail_obscure="",
                        thumbnail_natural=True,
                        unexplained_number="",
                    )
                ]
            )
        return te.VerdictBatch(verdicts=[te.Verdict(id=0, keep=True, reason="", quality=3, rank=1)])


def test_the_cold_reader_gets_the_pairs_alone(tmp_path: Path) -> None:
    llm = FakeLLM()
    script = _script()
    found = te.search(script, None, Settings(), llm)  # type: ignore[arg-type]
    assert [p.title for p in found.finalists] == ["Le bloc repêché au fond"]
    seen = llm.prompts[te.ColdBatch]
    for secret in (*STORY, script.title, "Des plongeurs remontent"):
        assert secret not in seen


@pytest.mark.parametrize("schema", [te.CandidateBatch, te.ColdBatch, te.VerdictBatch])
def test_a_failed_call_saves_nothing(tmp_path: Path, schema: type) -> None:
    (tmp_path / "script.json").write_text(_script().model_dump_json(), encoding="utf-8")
    with pytest.raises(te.TitleError):
        te.run_titles(tmp_path, Settings(), FakeLLM(schema))  # type: ignore[arg-type]
    assert not (tmp_path / te.TITLES_FILE).exists()


def test_searches_are_kept_and_an_unreadable_file_is_empty(tmp_path: Path) -> None:
    (tmp_path / "script.json").write_text(_script().model_dump_json(), encoding="utf-8")
    for _ in range(te.MAX_SEARCHES + 1):
        te.run_titles(tmp_path, Settings(), FakeLLM())  # type: ignore[arg-type]
    assert len(te.read_titles(tmp_path).searches) == te.MAX_SEARCHES
    (tmp_path / te.TITLES_FILE).write_text("{", encoding="utf-8")
    assert te.read_titles(tmp_path).searches == []


def test_no_judged_pair_enters_a_prompt() -> None:
    spec = importlib.util.spec_from_file_location("eval_titles", ROOT / "scripts/eval_titles.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    prompts = te.WRITE_SYSTEM + te.READER_SYSTEM + te.AUTHOR_SYSTEM
    prompts += "".join(p.read_text(encoding="utf-8") for p in (ROOT / "prompts").glob("*.txt"))
    for _, title, thumbnail, _, _ in module.PAIRS:
        assert title.lower() not in prompts.lower()
        assert thumbnail.lower() not in prompts.lower()
