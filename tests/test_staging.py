"""The description of a scene for the 2D engine (#178): the choice table, the variety rule, the trigger word."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from video_pipeline import quality
from video_pipeline.config import Settings
from video_pipeline.script_generator import ScriptGenerator
from video_pipeline.script_models import Scene, Script, Staging, staging_problems, validate_script
from video_pipeline.staging import (
    ARRIVAL_LEAD,
    candidates,
    plan_recipes,
    reason,
    timing_problems,
    trigger_instant,
)
from video_pipeline.timeline import SceneTiming, Timeline, WordTiming

EXAMPLE: dict[str, Any] = json.loads(Path("examples/script_example.json").read_text(encoding="utf-8"))


def stage(subject: str, action: str = "none", framing: str = "medium", **extra: Any) -> Staging:
    data: dict[str, Any] = {
        "subject": subject,
        "action": action,
        "framing": framing,
        "trigger": "mot",
        "decor": "a quiet street",
        "decor_id": "street",
    }
    return Staging.model_validate(data | extra)


# --- the table, row by row -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("staging", "expected"),
    [
        (stage("object", "manipulates"), []),
        (stage("scenery"), ["living_set"]),
        (stage("group", "cheers"), ["living_scene", "living_set"]),
        (stage("group", "reacts"), ["living_scene", "living_set"]),
        (stage("group", "moves"), ["living_scene", "living_set"]),
        (stage("character", "moves"), ["entrance", "presence"]),
        (stage("character", "arrives"), ["entrance", "presence"]),
        (stage("character", "reacts", "close_up"), ["presence", "entrance"]),
        (stage("character", "manipulates", "close_up"), ["presence", "entrance"]),
        (stage("character", "reacts", "medium"), ["presence", "entrance"]),
        (stage("character", "none", "wide"), ["presence", "entrance"]),
        (stage("character", "cheers", "wide"), ["presence", "entrance"]),
    ],
)
def test_the_table_row_by_row(staging: Staging, expected: list[str]) -> None:
    assert candidates(staging) == expected


def test_the_action_decides_before_the_framing_for_a_character_that_moves() -> None:
    assert candidates(stage("character", "moves", "close_up"))[0] == "entrance"


# --- the variety rule ------------------------------------------------------------------------------------------


def test_never_more_than_two_in_a_row_the_same_recipe() -> None:
    same = [stage("character", "reacts")] * 6
    assert plan_recipes(same) == ["presence", "presence", "entrance", "presence", "presence", "entrance"]


def test_without_a_second_choice_the_first_is_kept() -> None:
    assert plan_recipes([stage("group", "cheers")] * 4) == [
        "living_scene", "living_set", "living_scene", "living_set",
    ], "a whole picture with characters is never used twice in a row (#290)"  # fmt: skip
    # An object has no plan type since #279 (the gesture was removed): a fixed image, which the engine never plays.
    assert plan_recipes([stage("object", "manipulates")] * 3) == [None] * 3


def test_the_plan_is_deterministic_and_a_missing_description_breaks_the_run() -> None:
    scenes: list[Staging | None] = [stage("character")] * 2 + [None] + [stage("character")] * 2
    expected = ["presence", "presence", None, "presence", "presence"]
    assert plan_recipes(scenes) == plan_recipes(scenes) == expected


#: The 17 scenes of the « chat maire » video, described by hand in the prototype (plan.py): subject, action, framing.
MAYOR_CAT = [
    ("character", "reacts", "close_up"),
    ("scenery", "none", "wide"),
    ("character", "arrives", "medium"),
    ("character", "reacts", "medium"),
    ("scenery", "none", "wide"),
    ("object", "manipulates", "medium"),
    ("group", "reacts", "close_up"),
    ("object", "manipulates", "close_up"),
    ("character", "reacts", "close_up"),
    ("group", "cheers", "medium"),
    ("group", "reacts", "medium"),
    ("group", "reacts", "wide"),
    ("group", "reacts", "medium"),
    ("character", "reacts", "close_up"),
    ("character", "reacts", "wide"),
    ("group", "reacts", "medium"),
    ("character", "reacts", "close_up"),
]


def test_the_mayor_cat_video_gives_the_distribution_of_the_prototype() -> None:
    chosen = plan_recipes([stage(*row) for row in MAYOR_CAT])
    assert len(chosen) == 17
    assert Counter(chosen) == {"living_set": 4, "living_scene": 4, "presence": 6, None: 2, "entrance": 1}


def test_the_reason_is_in_french_and_names_the_second_choice() -> None:
    assert reason(stage("character", "arrives"), "entrance") == "personnage qui arrive : entrée en scène"
    assert "deuxième choix" in reason(stage("character", "reacts"), "entrance")


# --- old scripts -----------------------------------------------------------------------------------------------


def test_a_script_without_staging_loads_and_gets_no_new_warning() -> None:
    data = json.loads(json.dumps(EXAMPLE))
    for scene in data["scenes"]:
        scene.pop("staging")
    for member in data["cast"]:
        member.pop("size")
    script = Script.model_validate(data)
    assert all(scene.staging is None for scene in script.scenes) and script.cast[0].size == "adult"
    assert not any("staging" in p for p in validate_script(script, Settings()))
    assert plan_recipes([scene.staging for scene in script.scenes]) == [None] * len(script.scenes)
    assert quality.script_warnings(script) == quality.script_warnings(Script.model_validate(EXAMPLE))


def test_a_script_written_by_claude_must_describe_every_scene() -> None:
    data = json.loads(json.dumps(EXAMPLE))
    data["scenes"][3].pop("staging")
    problems = validate_script(Script.model_validate(data), Settings(), require_motion=True)
    assert "scène 3 : staging absent (sujet, action, cadrage, mot déclencheur, décor)" in problems


def test_the_example_is_valid_for_the_engine() -> None:
    script = Script.model_validate(EXAMPLE)
    assert not [p for p in validate_script(script, Settings(), require_motion=True) if "staging" in p]


# --- the trigger word ------------------------------------------------------------------------------------------


def scene(text: str, **staging: Any) -> Scene:
    base = {
        "text": text,
        "beat": "stakes",
        "shot": {"frame": "x", "motion": "y", "characters": [], "camera": "static", "light": "z"},
        "claims": [],
    }
    return Scene.model_validate(base | {"staging": stage(staging.pop("subject", "character"), **staging).model_dump()})


@pytest.mark.parametrize(
    ("text", "trigger", "expected"),
    [
        ("Un chaton arrive sur la place.", "chaton", None),
        ("Un chaton arrive sur la place.", "Chaton", None),
        ("Elle tombe… Soudain !", "soudain", None),  # punctuation and case do not count
        ("Elle tombe… Soudain !", "Soudain !", None),
        ("Le roi renonce à l'Église.", "Église", "le mot déclencheur « Église » n'est pas dans le texte de la scène"),
        ("Un chaton arrive.", "un chaton", "le mot déclencheur fait 2 mots, un seul est attendu"),
        ("Un chaton arrive.", "  ", "mot déclencheur vide : choisis un mot du texte de la scène"),
        ("Un chaton arrive.", "souris", "le mot déclencheur « souris » n'est pas dans le texte de la scène"),
    ],
)
def test_the_trigger_is_one_word_of_the_text(text: str, trigger: str, expected: str | None) -> None:
    problems = staging_problems(4, scene(text, trigger=trigger))
    if expected is None:
        assert not [p for p in problems if "trigger" in p]
    else:
        assert f"scène 4 : staging.trigger : {expected}" in problems


def timing(text: str, starts: list[float], duration: float, offset: float = 10.0) -> SceneTiming:
    words = [
        WordTiming(text=w, start=offset + s, end=offset + s + 0.2) for w, s in zip(text.split(), starts, strict=True)
    ]
    return SceneTiming(index=0, text=text, audio_path="", start=offset, duration=duration, words=words)


def test_the_instant_is_the_first_occurrence_from_the_start_of_the_scene() -> None:
    t = timing("Le roi dit : le roi part.", [0.0, 0.4, 0.8, 1.0, 1.4, 1.8, 2.2], 3.0)
    assert trigger_instant(t, "roi") == pytest.approx(0.4)
    assert trigger_instant(t, "part.") == pytest.approx(2.2)
    assert trigger_instant(t, "absent") is None


def test_an_arrival_too_early_is_a_warning() -> None:
    staging = stage("character", "arrives", trigger="chaton")
    early = timing("Un chaton arrive.", [0.0, 0.2, 0.9], 2.0)
    late = timing("Soudain un chaton arrive.", [0.0, 0.5, 1.0, 1.5], 3.0)
    assert any(f"{ARRIVAL_LEAD}" in p for p in timing_problems(0, staging, "entrance", early))
    assert timing_problems(0, staging, "entrance", late) == []
    assert timing_problems(0, staging, "presence", early) == [], "the other recipes ignore the trigger"


def test_the_quality_panel_collects_the_timing_warnings_under_r16() -> None:
    data = json.loads(json.dumps(EXAMPLE))
    script = Script.model_validate(data)
    # scene 11 is an entrance: with every word read at once, its trigger word falls before the arrival can be in place
    words = script.scenes[11].text.split()
    starts = [0.0 for _ in words]
    timeline = Timeline(
        voice_engine="test",
        scenes=[timing(script.scenes[11].text, starts, 4.0).model_copy(update={"index": 11})],
    )
    found = quality.staging_warnings(script, timeline)
    assert found and {w.rule for w in found} == {"R16"} and all(w.stage == "voice" and w.scene == 11 for w in found)
    assert quality.staging_warnings(script, Timeline(voice_engine="test", scenes=[])) == []


# --- consistency of the fields ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("staging", "message"),
    [
        ({"subject": "object", "action": "manipulates", "target": "the desk"}, "staging.object vide"),
        ({"subject": "character", "action": "manipulates"}, "staging.object vide"),
        ({"decor": " "}, "staging.decor vide"),
        ({"decor_id": "Village Square"}, "staging.decor_id « Village Square » invalide"),
    ],
)
def test_inconsistent_fields_are_returned_to_claude(staging: dict[str, Any], message: str) -> None:
    problems = staging_problems(2, scene("Un mot suffit.", trigger="mot", **staging))
    assert any(message in p for p in problems), problems


def test_a_scenery_scene_shows_nobody() -> None:
    s = scene("Un mot suffit.", trigger="mot", subject="scenery").model_copy(deep=True)
    s.shot.characters = ["edward"]
    assert any("scenery" in p for p in staging_problems(0, s))


def test_an_object_scene_needs_no_target_any_more() -> None:
    s = scene(
        "Elle glisse le bulletin.",
        trigger="bulletin",
        subject="object",
        action="manipulates",
        object="a ballot",
    )
    assert staging_problems(0, s) == []


# --- what Claude is told ---------------------------------------------------------------------------------------


def test_claude_is_never_offered_rain_and_gets_the_closed_lists() -> None:
    schema = Script.model_json_schema()
    ambience = schema["$defs"]["Staging"]["properties"]["ambience"]
    assert sorted(ambience["enum"]) == ["dust", "none", "smoke", "snow"]
    assert "staging" in schema["$defs"]["Scene"]["properties"]
    assert schema["$defs"]["Character"]["properties"]["size"]["enum"] == ["adult", "child", "animal"]
    prompt = ScriptGenerator._load_system_prompt()
    for word in ("Mise en scène", "trigger", "decor_id", "cheers", "manipulates", "close_up", "pas de pluie"):
        assert word in prompt
    assert "R16" not in prompt, "the comment lines are stripped before the prompt is sent"


# --- the « gesture » plan was removed (#279) -------------------------------------------------------------------


def test_an_object_scene_has_no_plan_type_and_is_a_fixed_image_by_default() -> None:
    from video_pipeline.scene2d_choices import SceneChoice, resolved_mode

    staging = stage("object", "manipulates", object="a pen")
    assert candidates(staging) == [] and plan_recipes([staging]) == [None]
    assert resolved_mode({"staging": staging.model_dump()}) == "still"
    assert resolved_mode({"staging": staging.model_dump()}, SceneChoice(mode="clip")) == "clip"


def test_the_target_is_no_longer_asked_of_claude_but_old_scripts_still_load() -> None:
    schema = Script.model_json_schema()
    assert "target" not in schema["$defs"]["Staging"]["properties"]
    assert stage("object", "manipulates", object="a pen", target="the desk").target == "the desk"
