"""The « Qualité » panel (#120): the warnings of the existing checks by stage, never blocking, no new rule."""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

from video_pipeline.app.run_detail import build_detail
from video_pipeline.core import run_state as rs
from video_pipeline.core.config import Settings
from video_pipeline.workflow.quality import SOURCES_URL, collect

from .test_run_page import full_run

REGISTRY = Path("docs/attention-sources.md").read_text(encoding="utf-8")
ROWS = set(re.findall(r"^\| (R\d+) \|", REGISTRY, flags=re.M))


def _issue(kind: str = "hook_question", scene: int = 0) -> SimpleNamespace:
    return SimpleNamespace(kind=kind, kind_label="accroche", explanation="pas de question", scene=scene)


def test_nothing_to_report_gives_an_empty_panel() -> None:
    assert collect(Settings(), None, [], [], None, [], None) == []


def test_each_check_lands_on_its_stage_with_its_rule() -> None:
    found = collect(
        Settings(),
        None,
        [_issue("hook_question"), _issue("misleading", 2)],
        ["scène 3 : trop vite"],
        "Le clip du hook bouge à peine",
        ["scène 2 : mot clé « introuvable » introuvable dans le texte lu"],
        "la musique « x » n'existe plus",
    )
    by = {(w.stage, w.rule) for w in found}
    assert by == {
        ("script", "R2"),
        ("script", "R11"),
        ("voice", "R7"),
        ("clips", "R1"),
        ("assemble", "R4"),
        ("assemble", "R10"),
    }
    assert next(w for w in found if w.rule == "R11").scene == 2


def test_an_outdated_review_says_nothing_about_the_script_as_it_is() -> None:
    assert collect(Settings(), None, [_issue()], [], None, [], None, review_outdated=True) == []


def test_every_rule_used_exists_in_the_registry() -> None:
    found = collect(
        Settings(),
        None,
        [_issue(kind) for kind in ("hook_payoff", "hook_silent", "hook_untrue", "other")],
        ["x"],
        "x",
        ["autre"],
        "x",
    )
    assert {w.rule for w in found} <= ROWS


def test_the_detail_carries_the_panel_and_a_missing_key_word_is_reported(tmp_path: Path) -> None:
    run = full_run(tmp_path)
    script = json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))
    script["scenes"][0]["emphasis"] = "introuvable"
    (run / rs.SCRIPT).write_text(json.dumps(script), encoding="utf-8")
    detail = build_detail(run, Settings())
    found = [w for w in detail.quality if w.stage == "assemble" and "introuvable" in w.message]
    assert found and found[0].rule == "R4" and found[0].url == SOURCES_URL


def test_a_run_without_script_or_voice_has_an_empty_panel_and_a_broken_script_does_not_break_it(tmp_path: Path) -> None:
    run = full_run(tmp_path)
    (run / rs.SCRIPT).write_text("{ not json", encoding="utf-8")
    detail = build_detail(run, Settings())
    assert [w for w in detail.quality if w.stage == "script"] == []
