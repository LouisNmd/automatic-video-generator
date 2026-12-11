"""Where the average viewer stops (ticket #104)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from video_pipeline.app import stats_api
from video_pipeline.stats.reach import average_seconds, reached_scene
from video_pipeline.stats.youtube import YouTubeStats
from video_pipeline.timeline import SceneTiming, Timeline

from .test_stats import FakeSession

BEATS = ["hook", "context", "stakes", "turn", "payoff"]


def _timeline() -> Timeline:
    scenes = [SceneTiming(index=i, text=f"s{i}", audio_path="", start=i * 8.0, duration=8.0) for i in range(5)]
    return Timeline(voice_engine="test", scenes=scenes)


def test_an_average_in_the_middle_of_a_scene() -> None:
    reach = reached_scene(19.0, _timeline(), BEATS)
    assert reach is not None
    assert (reach.scene, reach.beat, reach.through) == (2, "stakes", False)
    assert round(reach.ratio, 3) == round(19 / 40, 3)


def test_an_average_exactly_on_a_cut_belongs_to_the_next_scene() -> None:
    reach = reached_scene(8.0, _timeline(), BEATS)
    assert reach is not None and reach.scene == 1


def test_an_average_beyond_the_end_means_loops() -> None:
    reach = reached_scene(55.0, _timeline(), BEATS)
    assert reach is not None
    assert (reach.scene, reach.beat, reach.through) == (4, "payoff", True)
    assert reach.ratio > 1


def test_a_null_average_stays_on_the_first_scene() -> None:
    reach = reached_scene(0.0, _timeline(), BEATS)
    assert reach is not None and (reach.scene, reach.beat) == (0, "hook")


def test_no_average_negative_or_no_timeline_gives_nothing() -> None:
    assert reached_scene(None, _timeline(), BEATS) is None
    assert reached_scene(-1.0, _timeline(), BEATS) is None
    assert reached_scene(10.0, None, BEATS) is None
    assert reached_scene(10.0, Timeline(voice_engine="t", scenes=[]), BEATS) is None


def test_missing_beats_give_an_empty_beat() -> None:
    reach = reached_scene(30.0, _timeline(), [])
    assert reach is not None and reach.beat == ""


def test_the_units_of_each_platform() -> None:
    assert average_seconds("youtube", {"averageViewDuration": 14.5}) == 14.5
    assert average_seconds("instagram", {"ig_reels_avg_watch_time": 12500.0}) == 12.5
    assert average_seconds("instagram", {"ig_reels_avg_watch_time": None}) is None
    assert average_seconds("youtube", {}) is None


def test_the_retention_curve_is_kept_when_the_api_gives_one() -> None:
    body = {
        "columnHeaders": [{"name": "elapsedVideoTimeRatio"}, {"name": "audienceWatchRatio"}],
        "rows": [[0.01, 1.0], [0.5, 0.4], ["x", 1]],
    }
    curve = YouTubeStats(FakeSession({"/reports": body}), "at").retention("vid", "2026-12-01", "2026-12-14")
    assert curve == [[0.01, 1.0], [0.5, 0.4]]


def test_no_curve_for_a_short_is_not_an_error() -> None:
    refused = YouTubeStats(FakeSession({}), "at").retention("vid", "2026-12-01", "2026-12-14")
    empty = YouTubeStats(FakeSession({"/reports": {"columnHeaders": [], "rows": []}}), "at").retention(
        "vid", "2026-12-01", "2026-12-14"
    )
    assert refused == [] and empty == []


def _run_dir(tmp_path: Path, *, timeline: bool, script: bool = True) -> Path:
    if timeline:
        (tmp_path / "timeline.json").write_text(_timeline().model_dump_json(), encoding="utf-8")
    if script:
        scenes: list[dict[str, Any]] = [{"beat": b} for b in BEATS]
        (tmp_path / "script.json").write_text(json.dumps({"scenes": scenes}), encoding="utf-8")
    return tmp_path


def test_beats_are_read_from_the_script_and_a_broken_script_gives_none(tmp_path: Path) -> None:
    assert stats_api._beats(_run_dir(tmp_path, timeline=False)) == BEATS
    (tmp_path / "script.json").write_text("{", encoding="utf-8")
    assert stats_api._beats(tmp_path) == []


def _with_stats(run: Path, **metrics: float | None) -> None:
    from video_pipeline.run_state import Publication, RunState
    from video_pipeline.stats.models import PlatformStats, RunStats

    state = RunState(topic="Le roi", created_at="2026-12-01T10:00:00+01:00")
    state.published["youtube"] = Publication(
        platform="youtube", url="https://youtu.be/abc", at="2026-12-02T10:00:00+01:00", method="manual"
    )
    state.save(run)
    stats = RunStats(
        platforms={
            "youtube": PlatformStats(status="ok", metrics=metrics, fetched_at="2026-12-03T10:00:00", video_id="abc")
        }
    )
    stats.save(run)


def test_the_results_carry_the_scene_reached_and_the_frieze(tmp_path: Path) -> None:
    run = _run_dir(tmp_path, timeline=True)
    _with_stats(run, averageViewDuration=19.0, views=10)
    results = stats_api.run_results(run, "roi")
    assert results.reach["youtube"].scene == 2 and results.reach["youtube"].percent == 47.5
    assert [s.beat for s in results.scenes] == BEATS and results.duration == 40.0


def test_a_run_without_timeline_has_results_but_no_reach(tmp_path: Path) -> None:
    run = _run_dir(tmp_path, timeline=False)
    _with_stats(run, averageViewDuration=19.0, views=10)
    results = stats_api.run_results(run, "roi")
    assert results.reach == {} and results.scenes == [] and results.platforms["youtube"].metrics["views"] == 10
