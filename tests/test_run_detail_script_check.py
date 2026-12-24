"""RunDetail.script_check: the rules of a good short, read without network, never breaking the page."""

from __future__ import annotations

import json
from pathlib import Path

from video_pipeline.app.run_detail import build_detail
from video_pipeline.core import run_state as rs
from video_pipeline.core.config import Settings

from .test_run_page import full_run


def test_script_check_of_a_valid_script(tmp_path: Path) -> None:
    run = full_run(tmp_path)
    detail = build_detail(run, Settings())
    assert detail.script_check is not None and detail.script_check.valid
    assert detail.script_check.duration is not None
    assert detail.max_scene_words == Settings().project.max_scene_words
    assert detail.max_hook_words == Settings().project.max_hook_words


def test_script_check_lists_the_rules_that_are_broken(tmp_path: Path) -> None:
    run = full_run(tmp_path)
    raw = json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))
    raw["scenes"][0]["text"] = " ".join(["mot"] * 40)
    (run / rs.SCRIPT).write_text(json.dumps(raw), encoding="utf-8")
    check = build_detail(run, Settings()).script_check
    assert check is not None and check.valid and check.problems


def test_script_check_is_none_without_a_script(tmp_path: Path) -> None:
    run = full_run(tmp_path)
    (run / rs.SCRIPT).unlink()
    detail = build_detail(run, Settings())
    assert detail.script_check is None
    assert "Pas encore de script" in detail.missing


def test_a_broken_script_does_not_break_the_detail(tmp_path: Path) -> None:
    run = full_run(tmp_path)
    (run / rs.SCRIPT).write_text("{ not json", encoding="utf-8")
    detail = build_detail(run, Settings())
    assert detail.script_check is None and detail.problems
    (run / rs.SCRIPT).write_text(json.dumps({"title": "x", "scenes": "nope"}), encoding="utf-8")
    broken = build_detail(run, Settings())
    assert broken.script_check is None or broken.script_check.valid is False
