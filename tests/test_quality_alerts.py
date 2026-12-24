"""#228: the list of the page's alerts has one source, with a level, and reading warnings know their scene."""

from __future__ import annotations

from video_pipeline.app.run_detail import QualityWarningView, _blocking
from video_pipeline.core.config import Settings
from video_pipeline.engines.montage.captions import GroupSpeed, ReadingSpeedIssue
from video_pipeline.workflow.quality import QualityWarning, collect


class _Step:
    def __init__(self, error: str | None) -> None:
        self.error = error


class _Check:
    def __init__(self, false_count: int, accepted: bool = False) -> None:
        self.false_count = false_count
        self.accepted_by_user = accepted


class _Detail:
    def __init__(self, steps: dict[str, _Step], check: _Check | None = None) -> None:
        self.steps = steps
        self.factcheck = check


def test_reading_warning_is_attached_to_its_scene_without_repeating_it() -> None:
    issue = ReadingSpeedIssue(2, GroupSpeed(2, 5, "un texte trop long", 18, 0.4, 45.0), 1, 17.0)
    found = collect(Settings(), None, [], [issue], None, [], None)
    assert [(w.stage, w.rule, w.scene) for w in found] == [("voice", "R7", 2)]
    # The page writes « Scène 3 » itself: the message does not say it a second time.
    assert not found[0].message.lower().startswith("scène")
    assert found[0].level == "watch"


def test_a_bare_reading_message_still_works_without_a_scene() -> None:
    found = collect(Settings(), None, [], ["trop vite"], None, [], None)
    assert found == [QualityWarning("voice", "R7", "trop vite")]


def test_blocking_items_are_listed_with_their_stage_and_level() -> None:
    detail = _Detail({"visuals": _Step("refusé"), "voice": _Step(None)}, _Check(2))
    found = _blocking(detail)  # type: ignore[arg-type]
    assert [(w.stage, w.level, w.rule) for w in found] == [("keyframes", "blocking", ""), ("factcheck", "blocking", "")]
    assert found[0].message == "Images : refusé"
    assert found[1].message == "2 affirmations jugées fausses."


def test_a_false_claim_kept_by_the_person_is_no_longer_blocking() -> None:
    assert _blocking(_Detail({}, _Check(1, accepted=True))) == []  # type: ignore[arg-type]
    assert _blocking(_Detail({}, _Check(1)))[0].message == "1 affirmation jugée fausse."  # type: ignore[arg-type]


def test_the_view_defaults_to_watch() -> None:
    view = QualityWarningView(stage="voice", rule="R7", message="m")
    assert view.level == "watch"
