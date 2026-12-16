"""The experiment log and the comparison of variants (#105): grouping, small groups, videos without readings."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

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
    assert found["flashes"] == "yes" and "title" not in found and found["music"] == "no"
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


def test_the_share_who_stayed_is_engaged_views_over_views_of_one_reading() -> None:
    from video_pipeline.stats.engaged import stayed_estimate

    found = stayed_estimate({"views": 188, "engagedViews": 83})
    assert found is not None and found.percent == 44.1 and found.margin == 7.0, "about ± 7 points at 188 views"
    big = stayed_estimate({"views": 800, "engagedViews": 500})
    assert big is not None and big.margin == 3.0, "about ± 3 points at 800 views"


def test_the_share_who_stayed_is_absent_without_a_usable_reading() -> None:
    from video_pipeline.stats.engaged import stayed_estimate

    assert stayed_estimate({"engagedViews": 40}) is None, "no views"
    assert stayed_estimate({"views": 0, "engagedViews": 0}) is None, "zero views"
    assert stayed_estimate({"views": None, "engagedViews": 3}) is None
    assert stayed_estimate({"views": 100, "engagedViews": None}) is None
    assert stayed_estimate({"views": 100, "engagedViews": 140}) is None, "inconsistent reading"


def test_the_live_counter_is_never_mixed_into_the_estimate() -> None:
    """Only the Analytics reading counts: a live view count read at another moment would give a false ratio."""
    from video_pipeline.app.stats_api import _result

    entry = PlatformStats(status="ok", metrics={"engagedViews": 50}, live={"views": 100})
    result = _result("youtube", entry)
    assert result.stayed_percent is None and result.stayed_margin is None
    entry = PlatformStats(status="ok", metrics={"views": 100, "engagedViews": 50}, live={"views": 9999})
    assert _result("youtube", entry).stayed_percent == 50.0
    assert _result("instagram", PlatformStats(status="ok", metrics={"views": 100})).stayed_percent is None


def test_the_ratio_is_compared_first_in_the_log_and_averaged_like_the_others() -> None:
    from video_pipeline.stats.variants import COMPARED, metric_value

    assert COMPARED["youtube"][0][0] == "stayed_ratio"
    assert metric_value("youtube", {"views": 200, "engagedViews": 100}, "stayed_ratio") == 50.0
    assert metric_value("youtube", {"views": 0}, "stayed_ratio") is None
    runs = [({"hook": "question"}, _stats(duration=10.0)) for _ in range(MIN_VIDEOS)]
    for _, stats in runs:
        stats.platforms["youtube"].metrics.update({"views": 100.0, "engagedViews": 60.0})
    hook = next(c for c in compare(runs)[0] if c.key == "hook")
    assert hook.groups[0].means["youtube"]["stayed_ratio"] == 60.0


@pytest.mark.parametrize(
    ("sentence", "kind"),
    [
        ("Elle survit trente-neuf jours.", "figure"),
        ("Elle survit 39 jours.", "figure"),
        ("Quatre-vingt-dix soldats fuient.", "figure"),
        ("Mille hommes disparaissent.", "figure"),
        ("Un chien errant fouille les ruines.", "statement"),
        ("Une femme traverse la rue.", "statement"),
        ("Pourquoi fuit-il ?", "question"),
        ("Pourquoi trente soldats fuient-ils ?", "question"),
        ("Il mesure la Terre.", "statement"),
    ],
)
def test_a_number_written_in_letters_is_a_figure_but_not_un_or_une(sentence: str, kind: str) -> None:
    assert hook_type(sentence) == kind


def test_a_run_without_these_figures_or_recorded_before_shows_as_before() -> None:
    from video_pipeline.run_state import RunState as State

    old = State.model_validate({"topic": "x", "variants": {"hook": "question"}})
    assert old.app_version == "" and old.variants == {"hook": "question"}
    runs = [({"hook": "question"}, RunStats()) for _ in range(MIN_VIDEOS)]
    assert compare(runs)[1] == 0


def test_the_app_version_is_recorded_with_the_variants_but_is_not_a_group(tmp_path: Path) -> None:
    from video_pipeline import __version__
    from video_pipeline.pipeline import Pipeline
    from video_pipeline.run_state import RunState as State

    State(topic="x").save(tmp_path)
    Pipeline(Settings())._record_variants(tmp_path)
    state = State.load(tmp_path)
    assert state.app_version == __version__ and "app_version" not in state.variants


def test_the_edit_fingerprint_is_recorded_at_assembly(tmp_path: Path) -> None:
    """#230: what the video was assembled with, so that a later change can be told from the server."""
    from video_pipeline.pipeline import Pipeline
    from video_pipeline.run_state import RunState as State
    from video_pipeline.validation import edit_fingerprint

    State(topic="x").save(tmp_path)
    assert State.load(tmp_path).edit_fingerprint == ""
    Pipeline(Settings())._record_variants(tmp_path)
    assert State.load(tmp_path).edit_fingerprint == edit_fingerprint(tmp_path, Settings())
