"""The four ideas after the hook and the natural writing (#502). No network."""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

from video_pipeline.app.plan_view import plan_view
from video_pipeline.core.config import DEFAULT_WRITING_STYLE, FORMER_WRITING_STYLE, ProjectConfig, Settings
from video_pipeline.core.script_models import Script
from video_pipeline.core.script_rules import validate_script
from video_pipeline.engines.factcheck.fact_checker import ClaimCheck, FactCheckReport
from video_pipeline.engines.script.scene_structure import delete_scene, move_scene

from .test_script_review import _generated

ROOT = Path(__file__).parents[1]


def _problems(change: Any = None) -> list[str]:
    data = _generated()
    if change:
        change(data["plan"])
    script = Script.model_validate(data)
    return [p for p in validate_script(script, Settings(), require_motion=True) if "plan" in p]


def test_a_complete_plan_passes_and_a_missing_one_is_asked_again() -> None:
    assert _problems() == []
    data = _generated()
    del data["plan"]
    script = Script.model_validate(data)
    assert any("plan absent" in p for p in validate_script(script, Settings(), require_motion=True))
    # Edited by hand, or written before: never blocked.
    assert validate_script(script, Settings()) == []


def test_each_free_check() -> None:
    last = len(_generated()["scenes"]) - 1
    assert "dernière" in _problems(lambda p: p["proof"].update(scenes=[last]))[0]
    assert "vide" in _problems(lambda p: p["belief"].update(sentence=" "))[0]
    assert "inexistantes : 99" in _problems(lambda p: p["novelty"].update(scenes=[99]))[0]
    assert "annoncée avant" in _problems(lambda p: p["deadline"].update(scenes=[last]))[0]
    assert "plus loin" in _problems(lambda p: p["deadline"].update(kind="delai", scenes=[6]))[0]
    assert _problems(lambda p: p["deadline"].update(kind="consequence", scenes=[6])) == []


def test_the_plan_follows_the_scenes() -> None:
    raw = _generated()
    moved, _ = move_scene(raw, 4, "down")
    assert moved["plan"]["belief"]["scenes"] == [4, 5]
    assert moved["plan"]["novelty"]["scenes"] == [2, 3]
    removed, _, warnings = delete_scene(copy.deepcopy(raw), 3, 2)
    assert removed["plan"]["novelty"]["scenes"] == [2] and removed["plan"]["proof"]["scenes"] == [7, 8]
    assert warnings == []


def test_the_former_default_style_follows_the_new_one_and_a_personal_one_stays() -> None:
    assert ProjectConfig(writing_style=FORMER_WRITING_STYLE).writing_style == DEFAULT_WRITING_STYLE
    assert ProjectConfig(writing_style="Très sec.").writing_style == "Très sec."
    assert "littéraire" not in DEFAULT_WRITING_STYLE
    settings_file = (ROOT / "config/settings.yaml").read_text(encoding="utf-8")
    assert json.dumps(DEFAULT_WRITING_STYLE, ensure_ascii=False) in settings_file


def test_no_judged_sentence_is_in_a_prompt() -> None:
    judged = (ROOT / "tests/fixtures/orchidee_jugee.md").read_text(encoding="utf-8")
    quoted = " ".join(line[2:] for line in judged.splitlines() if line.startswith("> "))
    sentences = [s.strip() for s in re.split(r"(?<=[.!?…])\s+", quoted) if len(s.split()) > 3]
    assert len(sentences) > 20
    prompts = [p.read_text(encoding="utf-8") for p in (ROOT / "prompts").glob("*.txt")]
    everything = "\n".join([*prompts, DEFAULT_WRITING_STYLE])
    assert not [s for s in sentences if s in everything]


def test_the_screen_gets_the_four_ideas_and_flags_a_weak_proof(tmp_path: Path) -> None:
    raw = _generated()
    assert [v.label for v in plan_view(tmp_path, raw)] == ["Nouveau", "Croyance", "Échéance (conséquence)", "Preuve"]
    claim = raw["scenes"][9]["claims"][0]
    check = ClaimCheck(scene=9, claim=claim, verdict="doubtful", explanation="", correction="", source_numbers=[])
    FactCheckReport(script_hash="x", checks=[check], sources=[], scene_hashes={}).save(tmp_path / "factcheck.json")
    views = plan_view(tmp_path, raw)
    assert views[-1].warning and not any(v.warning for v in views[:-1])
    del raw["plan"]
    assert plan_view(tmp_path, raw) == []
