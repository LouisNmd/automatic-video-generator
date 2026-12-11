"""The experiment log and the comparison of variants (#105): grouping, small groups, videos without readings."""

from __future__ import annotations

import json
from pathlib import Path

from video_pipeline import run_state as rs
from video_pipeline.config import Settings
from video_pipeline.stats.models import PlatformStats, RunStats
from video_pipeline.stats.variants import MIN_VIDEOS, compare, hook_type, variants_of


def _stats(views: float | None = 100, duration: float = 10.0) -> RunStats:
    metrics = {"views": views, "averageViewDuration": duration, "averageViewPercentage": 50.0, "shares": 3.0}
    return RunStats(platforms={"youtube": PlatformStats(status="ok", metrics=metrics)})


def test_hook_types() -> None:
    assert hook_type("Pourquoi ce roi a-t-il fui ? Personne ne sait.") == "question"
    assert hook_type("En 1347, la peste arrive. Elle tue.") == "figure"
    assert hook_type("Il a tout quitté. Il avait 3 enfants.") == "statement"
    assert hook_type("") == "statement"


def test_variants_are_read_from_the_run_without_typing(tmp_path: Path) -> None:
    RunStateStub = rs.RunState(topic="x")
    RunStateStub.save(tmp_path)
    (tmp_path / rs.SCRIPT).write_text(
        json.dumps({"emotion": "awe", "scenes": [{"text": "Qui a fait ça ? Un roi."}]}), encoding="utf-8"
    )
    (tmp_path / rs.ASSEMBLY).write_text(
        json.dumps({"flash_scenes": [2], "title": True, "music": "none"}), encoding="utf-8"
    )
    found = variants_of(tmp_path, Settings())
    assert found["hook"] == "question" and found["emotion"] == "awe"
    assert found["flashes"] == "yes" and found["title"] == "yes" and found["music"] == "no"
    assert found["pacing"] == "regular" and found["beat_pauses"] == "no"


def test_a_run_without_script_still_has_its_settings_variants(tmp_path: Path) -> None:
    rs.RunState(topic="x").save(tmp_path)
    found = variants_of(tmp_path, Settings())
    assert "hook" not in found and found["emotion"] == "none"


def test_groups_count_videos_and_hide_averages_below_the_threshold() -> None:
    runs = [({"title": "yes"}, _stats(duration=20.0)) for _ in range(MIN_VIDEOS)]
    runs += [({"title": "no"}, _stats(duration=10.0)) for _ in range(MIN_VIDEOS - 1)]
    comparisons, unrecorded = compare(runs)
    title = next(c for c in comparisons if c.key == "title")
    yes, no = (next(g for g in title.groups if g.value == v) for v in ("yes", "no"))
    assert (yes.videos, no.videos) == (MIN_VIDEOS, MIN_VIDEOS - 1) and unrecorded == 0
    assert yes.means["youtube"]["averageViewDuration"] == 20.0
    assert no.means == {} and not no.comparable


def test_a_video_without_statistics_is_counted_but_not_averaged() -> None:
    runs = [({"title": "yes"}, RunStats()) for _ in range(MIN_VIDEOS)]
    comparisons, _ = compare(runs)
    group = comparisons[0].groups[0]
    assert group.videos == MIN_VIDEOS and group.measured == {} and group.means == {}


def test_no_videos_gives_no_group_and_unlogged_videos_are_counted() -> None:
    assert compare([]) == ([], 0)
    comparisons, unrecorded = compare([({}, _stats()), ({}, _stats())])
    assert comparisons == [] and unrecorded == 2


def test_instagram_watch_time_is_compared_in_seconds() -> None:
    entry = PlatformStats(status="ok", metrics={"ig_reels_avg_watch_time": 12500.0, "reels_skip_rate": 0.4})
    runs = [({"music": "yes"}, RunStats(platforms={"instagram": entry})) for _ in range(MIN_VIDEOS)]
    comparisons, _ = compare(runs)
    assert comparisons[0].groups[0].means["instagram"]["ig_reels_avg_watch_time"] == 12.5
