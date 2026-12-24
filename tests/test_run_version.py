"""The page reads a run again when a file it shows changes (#464)."""

from __future__ import annotations

from pathlib import Path

import pytest

from video_pipeline.app.run_detail import WATCHED, run_version
from video_pipeline.engines.hook.hook_engine import keep_previous
from video_pipeline.engines.hook.models import HookResult


@pytest.mark.parametrize("name", WATCHED)
def test_writing_a_watched_file_changes_the_version(tmp_path: Path, name: str) -> None:
    before = run_version(tmp_path)
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}", encoding="utf-8")
    assert run_version(tmp_path) != before


def test_the_files_of_the_hook_stage_are_watched() -> None:
    assert {"hook.json", "hook_choice.json", "hook_history.json", "hook_before.json"} <= set(WATCHED)


def test_an_unreadable_search_is_not_no_search_and_is_copied_before_the_next_one(tmp_path: Path) -> None:
    assert HookResult.unreadable(tmp_path) == ""
    (tmp_path / "hook.json").write_text("{broken", encoding="utf-8")
    assert HookResult.load(tmp_path) is None
    assert HookResult.unreadable(tmp_path)
    keep_previous(tmp_path)
    keep_previous(tmp_path)
    for n in (1, 2):
        assert (tmp_path / f"hook_illisible_{n}.json").read_text(encoding="utf-8") == "{broken"
