"""The description of a scene for the 2D engine (#178): the choice table, the variety rule, the fields."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from video_pipeline.core.config import Settings
from video_pipeline.core.script_models import Scene, Script, Staging
from video_pipeline.core.script_rules import staging_problems, validate_script
from video_pipeline.core.staging import candidates, plan_recipes, reason
from video_pipeline.engines.script.script_generator import ScriptGenerator
from video_pipeline.workflow import quality

EXAMPLE: dict[str, Any] = json.loads(Path("examples/script_example.json").read_text(encoding="utf-8"))


def stage(subject: str, action: str = "none", framing: str = "medium", **extra: Any) -> Staging:
    data: dict[str, Any] = {
        "subject": subject,
        "action": action,
        "framing": framing,
        "decor": "a quiet street",
    }
    return Staging.model_validate(data | extra)


# --- the table, row by row -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("staging", "expected"),
    [
        (stage("object", "manipulates"), ["lit_object"]),
        (stage("scenery"), ["living_set"]),
        (stage("group", "cheers"), ["living_scene", "lit_character"]),
        (stage("group", "moves"), ["living_scene", "lit_character"]),
        (stage("character", "moves"), ["lit_character", "living_scene"]),
        (stage("character", "reacts", "close_up"), ["lit_character", "living_scene"]),
        (stage("character", "none", "wide"), ["lit_character", "living_scene"]),
    ],
)
def test_the_table_row_by_row(staging: Staging, expected: list[str]) -> None:
    assert candidates(staging) == expected


# --- the variety rule ------------------------------------------------------------------------------------------


def test_never_more_than_two_in_a_row_the_same_recipe() -> None:
    same = [stage("character", "reacts")] * 6
    assert plan_recipes(same) == ["lit_character", "lit_character", "living_scene"] * 2


def test_without_a_second_choice_the_first_is_kept() -> None:
    assert plan_recipes([stage("group", "cheers")] * 4) == [
        "living_scene", "lit_character", "living_scene", "lit_character",
    ], "a whole picture with characters is never used twice in a row (#290)"  # fmt: skip
    assert plan_recipes([stage("object", "manipulates")] * 3) == ["lit_object"] * 3


def test_the_plan_is_deterministic_and_a_missing_description_breaks_the_run() -> None:
    scenes: list[Staging | None] = [stage("character")] * 2 + [None] + [stage("character")] * 2
    expected = ["lit_character", "lit_character", None, "lit_character", "lit_character"]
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


def test_the_mayor_cat_video_is_mostly_characters_and_places() -> None:
    chosen = plan_recipes([stage(*row) for row in MAYOR_CAT])
    assert len(chosen) == 17 and set(chosen) == {"living_set", "living_scene", "lit_character", "lit_object"}
    assert Counter(chosen)["living_set"] == 2 and Counter(chosen)["lit_object"] == 2


def test_the_reason_is_in_french_and_names_the_second_choice() -> None:
    assert reason(stage("character", "arrives"), "lit_character").startswith("personnage")
    assert "deuxième choix" in reason(stage("character", "reacts"), "living_scene")


# --- old scripts -----------------------------------------------------------------------------------------------


def test_a_script_without_staging_loads_and_gets_no_new_warning() -> None:
    data = json.loads(json.dumps(EXAMPLE))
    for scene in data["scenes"]:
        scene.pop("staging")
    script = Script.model_validate(data)
    assert all(scene.staging is None for scene in script.scenes)
    assert not any("staging" in p for p in validate_script(script, Settings()))
    assert plan_recipes([scene.staging for scene in script.scenes]) == [None] * len(script.scenes)
    assert quality.script_warnings(script) == quality.script_warnings(Script.model_validate(EXAMPLE))


def test_a_script_written_by_claude_must_describe_every_scene() -> None:
    data = json.loads(json.dumps(EXAMPLE))
    data["scenes"][3].pop("staging")
    problems = validate_script(Script.model_validate(data), Settings(), require_motion=True)
    assert "scène 3 : staging absent (sujet, action, cadrage, décor)" in problems


def test_the_example_is_valid_for_the_engine() -> None:
    script = Script.model_validate(EXAMPLE)
    assert not [p for p in validate_script(script, Settings(), require_motion=True) if "staging" in p]


def scene(text: str, **staging: Any) -> Scene:
    base = {
        "text": text,
        "beat": "stakes",
        "shot": {"frame": "x", "motion": "y", "characters": [], "camera": "static", "light": "z"},
        "claims": [],
    }
    return Scene.model_validate(base | {"staging": stage(staging.pop("subject", "character"), **staging).model_dump()})


# --- consistency of the fields ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("staging", "message"),
    [
        ({"subject": "object", "action": "manipulates", "target": "the desk"}, "staging.object vide"),
        ({"subject": "character", "action": "manipulates"}, "staging.object vide"),
        ({"decor": " "}, "staging.decor vide"),
    ],
)
def test_inconsistent_fields_are_returned_to_claude(staging: dict[str, Any], message: str) -> None:
    problems = staging_problems(2, scene("Un mot suffit.", **staging))
    assert any(message in p for p in problems), problems


def test_a_scenery_scene_shows_nobody() -> None:
    s = scene("Un mot suffit.", subject="scenery").model_copy(deep=True)
    s.shot.characters = ["edward"]
    assert any("scenery" in p for p in staging_problems(0, s))


def test_an_object_scene_needs_no_target_any_more() -> None:
    s = scene("Elle glisse le bulletin.", subject="object", action="manipulates", object="a ballot")
    assert staging_problems(0, s) == []


# --- what Claude is told ---------------------------------------------------------------------------------------


def test_claude_writes_rain_in_the_decor_and_gets_the_closed_lists() -> None:
    schema = Script.model_json_schema()
    ambience = schema["$defs"]["Staging"]["properties"]["ambience"]
    assert sorted(ambience["enum"]) == ["dust", "none", "smoke", "snow"]
    assert "staging" in schema["$defs"]["Scene"]["properties"]
    assert "size" not in schema["$defs"]["Character"]["properties"]
    assert not {"trigger", "decor_id"} & set(schema["$defs"]["Staging"]["properties"])
    prompt = ScriptGenerator(Settings(), llm=object())._load_system_prompt()  # type: ignore[arg-type]
    for word in ("Mise en scène", "cheers", "manipulates", "close_up", "drizzle"):
        assert word in prompt
    assert "R16" not in prompt and "trigger" not in prompt and "decor_id" not in prompt


# --- the « gesture » plan was removed (#279) -------------------------------------------------------------------


def test_an_object_scene_is_drawn_by_the_engine_unless_another_mode_is_chosen() -> None:
    from video_pipeline.core.scene2d_choices import SceneChoice, resolved_mode

    staging = stage("object", "manipulates", object="a pen")
    assert resolved_mode({"staging": staging.model_dump()}) == "2d"
    assert resolved_mode({"staging": staging.model_dump()}, SceneChoice(mode="clip")) == "clip"
    assert resolved_mode({"text": "no description"}) == "still"


def test_the_target_is_no_longer_asked_of_claude_but_old_scripts_still_load() -> None:
    schema = Script.model_json_schema()
    assert "target" not in schema["$defs"]["Staging"]["properties"]
    assert stage("object", "manipulates", object="a pen", target="the desk").target == "the desk"
