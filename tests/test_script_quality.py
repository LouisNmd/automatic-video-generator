from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from video_pipeline import run_state as rs
from video_pipeline.config import Settings
from video_pipeline.fact_checker import ClaimCheck, FactCheckReport, script_hash
from video_pipeline.pipeline import FactCheckBlocked, Pipeline
from video_pipeline.script_generator import ScriptGenerator
from video_pipeline.script_models import Script, validate_script

EXAMPLE = json.loads(Path("examples/script_example.json").read_text(encoding="utf-8"))


def test_example_script_is_valid() -> None:
    assert validate_script(Script.model_validate(EXAMPLE), Settings()) == []


def test_too_short_script_is_rejected() -> None:
    short = Script.model_validate({**EXAMPLE, "scenes": EXAMPLE["scenes"][:2]})
    problems = validate_script(short, Settings())
    assert any("scènes" in p for p in problems)
    assert any("mots" in p for p in problems)


class FakeLLM:
    def __init__(self, answers: list[Script]) -> None:
        self.answers = answers
        self.prompts: list[str] = []

    def parse(self, system: str, user: str, schema: type, **_: Any) -> Any:
        self.prompts.append(user)
        return self.answers.pop(0)


def test_generator_retries_with_the_problems(tmp_path: Path) -> None:
    bad = Script.model_validate({**EXAMPLE, "scenes": EXAMPLE["scenes"][:2]})
    good = Script.model_validate(EXAMPLE)
    llm = FakeLLM([bad, good])
    data = ScriptGenerator(Settings(), llm=llm).generate("Edward VIII", tmp_path / "script.json")  # type: ignore[arg-type]
    assert len(llm.prompts) == 2
    assert "corrige" in llm.prompts[1]
    assert data["scenes"] == EXAMPLE["scenes"]


def _report(script: dict[str, Any], verdict: str) -> FactCheckReport:
    return FactCheckReport(
        script_hash=script_hash(script),
        checks=[ClaimCheck(scene=1, claim="x", verdict=verdict, explanation="y", correction="", source_numbers=[1])],  # type: ignore[arg-type]
        sources=[{"title": "Wikipédia", "url": "https://fr.wikipedia.org/wiki/Édouard_VIII"}],
    )


class FakeChecker:
    def __init__(self, verdict: str) -> None:
        self.verdict = verdict
        self.calls = 0

    def check(self, script: dict[str, Any]) -> FactCheckReport:
        self.calls += 1
        return _report(script, self.verdict)


def _run_with_script(tmp_path: Path) -> tuple[Pipeline, Path]:
    settings = Settings()
    settings.output_dir = tmp_path
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    rs.RunState(topic="t").save(run_dir)
    (run_dir / rs.SCRIPT).write_text(json.dumps(EXAMPLE), encoding="utf-8")
    return Pipeline(settings), run_dir


def test_false_claim_blocks_before_the_voice_until_accepted(tmp_path: Path) -> None:
    pipe, run_dir = _run_with_script(tmp_path)
    checker = FakeChecker("false")
    pipe._fact_checker = checker  # type: ignore[assignment]
    state = rs.RunState.load(run_dir)

    with pytest.raises(FactCheckBlocked, match="scène 1"):
        pipe._step_factcheck(run_dir, state, EXAMPLE, force=False, accept=False)
    assert rs.RunState.load(run_dir).steps["factcheck"].status == "failed"
    assert "Wikipédia" in (run_dir / rs.FACTCHECK_REPORT).read_text(encoding="utf-8")

    # Accepting reuses the stored report: no new (paid) search.
    report = pipe._step_factcheck(run_dir, state, EXAMPLE, force=False, accept=True)
    assert report is not None and report.accepted_by_user
    assert checker.calls == 1
    assert rs.RunState.load(run_dir).steps["factcheck"].status == "done"


def test_editing_the_text_triggers_a_new_check(tmp_path: Path) -> None:
    pipe, run_dir = _run_with_script(tmp_path)
    checker = FakeChecker("confirmed")
    pipe._fact_checker = checker  # type: ignore[assignment]
    state = rs.RunState.load(run_dir)
    pipe._step_factcheck(run_dir, state, EXAMPLE, force=False, accept=False)
    pipe._step_factcheck(run_dir, state, EXAMPLE, force=False, accept=False)
    assert checker.calls == 1
    edited = json.loads(json.dumps(EXAMPLE))
    edited["scenes"][0]["text"] = "Autre texte."
    pipe._step_factcheck(run_dir, state, edited, force=False, accept=False)
    assert checker.calls == 2
