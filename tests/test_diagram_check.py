"""The plan of the « schéma animé » and its checks (#510), on the three stories of the reference. No network."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from video_pipeline.core.diagram_check import numbers_in, plan_problems, spoken_at, usable
from video_pipeline.core.diagram_plan import (
    DiagramPlan,
    Sheet,
    Sightings,
    cleaned,
    load_plan,
    load_sightings,
    plan_path,
    save_plan,
    save_sightings,
    sightings_path,
)
from video_pipeline.core.timeline import SceneTiming, Timeline, WordTiming
from video_pipeline.engines.script.scene_structure import scene_edit_allowed

FIXTURES = Path(__file__).parent / "fixtures" / "diagram"
STORIES = ("newton", "darwin", "tartaglia")


def _story(name: str) -> tuple[DiagramPlan, list[dict[str, Any]], Timeline, Sightings, list[str]]:
    folder = FIXTURES / name
    script = json.loads((folder / "script.json").read_text(encoding="utf-8"))
    return (
        DiagramPlan.model_validate_json((folder / "plan.json").read_text(encoding="utf-8")),
        script["scenes"],
        Timeline.load(folder / "timeline.json"),
        Sightings.model_validate_json((folder / "sightings.json").read_text(encoding="utf-8")),
        [c["id"] for c in script.get("cast", [])],
    )


@pytest.mark.parametrize("name", STORIES)
def test_the_three_plans_of_the_reference_have_no_problem(name: str) -> None:
    plan, scenes, timeline, sightings, cast = _story(name)
    assert plan_problems(plan, scenes, timeline, sightings, cast) == {}
    drawable, reasons = usable(plan, scenes, timeline, sightings, cast)
    assert reasons == {} and drawable == plan


def _refused(index: int, **change: Any) -> list[str]:
    plan, scenes, timeline, sightings, cast = _story("newton")
    entry = plan.scenes[str(index)]
    entry.sheet = Sheet.model_validate({**entry.sheet.model_dump(), **change})
    return [p for problems in plan_problems(plan, scenes, timeline, sightings, cast).values() for p in problems]


def _first(figure: str) -> int:
    plan = _story("newton")[0]
    return next(int(i) for i, entry in plan.scenes.items() if entry.sheet.figure == figure)


@pytest.mark.parametrize(
    ("index", "change", "expected"),
    [
        (5, {"unit": "MÈTRES 12"}, "le nombre 12"),
        (5, {"value": 9}, "le nombre 9"),
        (3, {"date": "1670"}, "la date 1670"),
        (8, {"focus": "télescope"}, "introuvable"),
        (8, {"triggers": ["astrolabe"]}, "mot déclencheur"),
        (8, {"text": "UNE PLANCHE DE BOIS PERCÉE D UN TROU"}, "trop long"),
        (5, {"unit": ""}, "il manque l'unité"),
        (0, {"figure": "number", "value": 1, "unit": "X"}, "grande image"),
        (8, {"figure": "relation", "kind": "towards", "left": {"kind": "character", "name": "leibniz"}}, "inconnu"),
    ],
)
def test_each_mistake_is_refused_for_its_reason(index: int, change: dict[str, Any], expected: str) -> None:
    assert any(expected in problem for problem in _refused(index, **change))


def test_a_forgotten_verdict_a_taken_id_and_a_third_figure_in_a_row() -> None:
    assert any("jamais tranchée" in p for p in _refused(_first("verdict"), figure="picture"))
    assert any("déjà pris" in p for p in _refused(8, figure="belief", belief="verre", title="ON CROIT"))
    plan, scenes, timeline, sightings, cast = _story("newton")
    for i in (8, 9, 10):
        plan.scenes[str(i)].sheet = Sheet(figure="label", text="ICI", triggers=[scenes[i]["text"].split()[0]])
    assert "troisième « Repère »" in plan_problems(plan, scenes, timeline, sightings, cast)[10][0]


def test_numbers_are_whole_in_digits_or_in_words() -> None:
    assert 1 not in numbers_in("En 1666.")
    assert numbers_in("plus de six mètres") == {6}
    assert numbers_in("vingt-cinq fois") == {25}
    assert 5 in numbers_in("cinq fois plus longue")
    assert 30 in numbers_in("une trentaine de centimètres")
    assert numbers_in("10 000 hommes, puis 12") == {10000, 12}


def test_a_word_is_found_after_an_elision_or_as_the_start_of_a_longer_one() -> None:
    words = [WordTiming(text=t, start=i, end=i + 1) for i, t in enumerate(["L’accuse,", "les", "rouges."])]
    scene = SceneTiming(index=0, text="", audio_path="", start=0, duration=3, words=words)
    assert spoken_at(scene, "Accuse") == 0
    assert spoken_at(scene, "rouge") == 2
    assert spoken_at(scene, "bleu") is None and spoken_at(scene, "") is None


def test_whatever_the_files_hold_the_plan_can_be_drawn(tmp_path: Path) -> None:
    assert load_plan(tmp_path) == DiagramPlan() and load_sightings(tmp_path) == Sightings()
    plan_path(tmp_path).parent.mkdir()
    for broken in ("", "{", '{"scenes": 3}'):
        plan_path(tmp_path).write_text(broken, encoding="utf-8")
        sightings_path(tmp_path).write_text(broken, encoding="utf-8")
        assert load_plan(tmp_path) == DiagramPlan() and load_sightings(tmp_path) == Sightings()
    plan_path(tmp_path).write_text('{"unknown": 1, "scenes": {"99": {}, "x": {}}}', encoding="utf-8")
    _, scenes, timeline, sightings, cast = _story("newton")
    drawable, reasons = usable(load_plan(tmp_path), scenes, timeline, sightings, cast)
    assert list(drawable.scenes) == [str(i) for i in range(len(scenes))]
    assert {e.sheet.figure for e in drawable.scenes.values()} == {"picture"} and len(reasons) == len(scenes)
    assert usable(drawable, scenes, Timeline(voice_engine="x", scenes=[]), Sightings(), [])[1] == {}


def test_a_changed_sentence_gives_a_plain_picture_and_drops_the_belief_left_open() -> None:
    plan, scenes, timeline, sightings, cast = _story("newton")
    verdict = _first("verdict")
    scenes[verdict] = {**scenes[verdict], "text": "Autre phrase."}
    drawable, reasons = usable(plan, scenes, timeline, sightings, cast)
    assert reasons[verdict] == "la phrase a changé depuis la fiche"
    assert drawable.sheet(verdict).figure == "picture"
    assert drawable.sheet(_first("belief")).figure == "picture"


def test_read_and_written_the_files_stay_the_same(tmp_path: Path) -> None:
    plan, _, _, sightings, _ = _story("darwin")
    save_plan(tmp_path, plan)
    save_sightings(tmp_path, sightings)
    assert load_plan(tmp_path) == plan and load_sightings(tmp_path) == sightings
    assert cleaned(Sheet(figure="label", text="A", unit="M", value=3)) == Sheet(figure="label", text="A")


def test_a_plan_pins_the_scenes_to_their_position(tmp_path: Path) -> None:
    (tmp_path / "manifest.json").write_text('{"topic": "t"}', encoding="utf-8")
    allowed = scene_edit_allowed(tmp_path)
    save_plan(tmp_path, DiagramPlan())
    assert allowed[0] and not scene_edit_allowed(tmp_path)[0]


@pytest.mark.parametrize("change", [{"figure": "camembert"}, {"link": "ET DONC"}])
def test_an_unknown_figure_or_link_never_enters_a_sheet(change: dict[str, str]) -> None:
    with pytest.raises(ValueError):
        Sheet.model_validate(change)
