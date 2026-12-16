"""Optional varied pacing: short stakes, a longer scene before the payoff (ticket #116)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from video_pipeline.config import Settings
from video_pipeline.rhythm import pacing_problems
from video_pipeline.script_generator import ScriptGenerator
from video_pipeline.script_models import Script, validate_script

EXAMPLE: dict[str, Any] = json.loads(Path("examples/script_example.json").read_text(encoding="utf-8"))


def _script(stakes_words: int, before_payoff_words: int) -> Script:
    data = copy.deepcopy(EXAMPLE)
    for scene in data["scenes"]:
        if scene["beat"] == "stakes":
            scene["text"] = " ".join(["mot"] * stakes_words) + "."
    payoff = next(i for i, s in enumerate(data["scenes"]) if s["beat"] == "payoff")
    data["scenes"][payoff - 1]["text"] = " ".join(["mot"] * before_payoff_words) + "."
    return Script.model_validate(data)


def test_the_default_is_regular_and_changes_nothing() -> None:
    settings = Settings()
    assert settings.project.pacing == "regular"
    assert pacing_problems(_script(11, 4), "regular") == []
    prompt = ScriptGenerator(settings, llm=object())._user_prompt("Le roi")  # type: ignore[arg-type]
    assert "Rythme varié" not in prompt


def test_varied_asks_the_model_for_short_stakes_and_warns_about_the_clip_minimum() -> None:
    settings = Settings()
    settings.project.pacing = "varied"
    prompt = ScriptGenerator(settings, llm=object())._user_prompt("Le roi")  # type: ignore[arg-type]
    assert "Rythme varié" in prompt and "montée de stakes" in prompt
    assert f"{settings.clips.min_duration} secondes" in prompt


def test_varied_refuses_a_scene_before_the_payoff_that_is_not_longer_than_the_stakes() -> None:
    problems = pacing_problems(_script(8, 9), "varied")
    assert len(problems) == 1 and "rythme varié" in problems[0]


def test_varied_accepts_short_stakes_then_a_longer_scene() -> None:
    assert pacing_problems(_script(7, 16), "varied") == []


def test_a_script_written_by_claude_is_checked_only_in_varied_mode() -> None:
    script = _script(11, 8)
    regular = Settings()
    varied = Settings()
    varied.project.pacing = "varied"
    assert not any("rythme varié" in p for p in validate_script(script, regular, require_motion=True))
    assert any("rythme varié" in p for p in validate_script(script, varied, require_motion=True))
    # A script edited by hand is never blocked by it.
    assert not any("rythme varié" in p for p in validate_script(script, varied))


def test_the_setting_has_a_french_label() -> None:
    from video_pipeline.app.settings_form import LABELS

    assert LABELS["project.pacing"][0] == "Rythme des scènes"


# --------------------------------------------------------------------------- the rule at its edges (#215)


def _shaped(lengths: dict[int, int], beats: dict[int, str] | None = None) -> Script:
    """The example script with the word count of chosen scenes (index → words) and, if asked, other beats."""
    data = copy.deepcopy(EXAMPLE)
    for index, words in lengths.items():
        data["scenes"][index]["text"] = " ".join(["mot"] * words) + "."
    for index, beat in (beats or {}).items():
        data["scenes"][index]["beat"] = beat
    return Script.model_validate(data)


STAKES = (
    3,
    4,
    5,
    6,
)  # the scenes of the stakes in the example; the payoff starts at scene 11, so scene 10 is before it


def test_the_gap_exactly_equal_to_the_minimum_is_accepted_and_one_word_less_is_refused() -> None:
    from video_pipeline.rhythm import VARIED_MIN_GAP_WORDS

    stakes = {i: 8 for i in STAKES}
    assert pacing_problems(_shaped({**stakes, 10: 8 + VARIED_MIN_GAP_WORDS}), "varied") == []
    assert len(pacing_problems(_shaped({**stakes, 10: 8 + VARIED_MIN_GAP_WORDS - 1}), "varied")) == 1
    assert VARIED_MIN_GAP_WORDS == 2, "the value the prompt and the message announce"


def test_the_threshold_follows_the_mean_of_the_stakes_not_the_longest_scene() -> None:
    stakes = {3: 6, 4: 6, 5: 6, 6: 12}  # mean 7.5
    assert pacing_problems(_shaped({**stakes, 10: 10}), "varied") == []  # 10 >= 7.5 + 2
    assert len(pacing_problems(_shaped({**stakes, 10: 9}), "varied")) == 1  # 9 < 9.5


def test_only_the_stakes_count_in_the_mean_whatever_the_other_scenes_say() -> None:
    long_others = {i: 30 for i in (0, 1, 2, 7, 8, 9, 11, 12)}
    # Short stakes, a scene before the payoff only a little longer than the stakes: refused even if every other
    # scene is very long (a mean over all the scenes would accept it).
    assert len(pacing_problems(_shaped({**long_others, **{i: 8 for i in STAKES}, 10: 9}), "varied")) == 1
    # Long stakes (12) and a scene before the payoff of 14: accepted even if every other scene is very short.
    short_others = {i: 3 for i in (0, 1, 2, 7, 8, 9, 11, 12)}
    assert pacing_problems(_shaped({**short_others, **{i: 12 for i in STAKES}, 10: 14}), "varied") == []


def test_no_stakes_scene_means_no_remark() -> None:
    script = _shaped({10: 3}, beats={i: "context" for i in STAKES})
    assert pacing_problems(script, "varied") == []


def test_no_payoff_scene_means_no_remark() -> None:
    script = _shaped({10: 3, **{i: 20 for i in STAKES}}, beats={11: "turn", 12: "turn"})
    assert pacing_problems(script, "varied") == []


def test_a_payoff_in_first_position_means_no_remark() -> None:
    # Scene 0 is the payoff and nothing comes before it: there is no « scene before the payoff » to lengthen.
    script = _shaped({12: 3, **{i: 20 for i in STAKES}}, beats={0: "payoff", 11: "turn", 12: "turn"})
    assert pacing_problems(script, "varied") == []


def test_the_message_names_the_scene_before_the_payoff_and_gives_the_numbers() -> None:
    (message,) = pacing_problems(_shaped({3: 6, 4: 6, 5: 6, 6: 10, 10: 8}), "varied")
    assert message == (
        "rythme varié : la scène 10 (juste avant la chute) fait 8 mots ; elle doit être plus longue que la moyenne "
        "de la montée de stakes (7 mots) d'au moins 2 mots"
    )
