"""The drawings of the 2D engine (#179, #382): one per scene. Fake Gemini, no network."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import numpy as np
import pytest

pytest.importorskip("cv2")

from video_pipeline.core import costs
from video_pipeline.core.config import Settings
from video_pipeline.core.drawings import Mark, Marks, load_marks
from video_pipeline.core.hashing import sha256_file
from video_pipeline.core.script_models import Script
from video_pipeline.engines.images.layers import analysis, checks, marks
from video_pipeline.engines.images.layers import prompts as layer_prompts
from video_pipeline.engines.images.layers.compose import CANVAS, compose_still
from video_pipeline.engines.images.layers.generator import LAYERS_DIR, LayerGenerator
from video_pipeline.engines.images.visuals import KeyframeGenerator
from video_pipeline.engines.images.visuals.ai_image import ANATOMY_RULE, PORTRAIT_RULE, GeminiImageGenerator
from video_pipeline.engines.images.visuals.models import COMPOSED, GENERATED, MANUAL, ImageEntry
from video_pipeline.engines.motion2d import layer

from . import test_layers_drawings as d

EXAMPLE: dict[str, Any] = json.loads(Path("examples/script_example.json").read_text(encoding="utf-8"))
PRICE = 0.067


# --------------------------------------------------------------------------- the script of the tests


def _scene(text: str, characters: list[str], place: str, **staging: Any) -> dict[str, Any]:
    scene = json.loads(json.dumps(EXAMPLE["scenes"][0]))
    scene["text"] = text
    scene["emphasis"] = None
    scene["claims"] = []
    scene["shot"]["characters"] = characters
    scene["shot"]["light"] = "soft light"
    base = {"subject": "character", "action": "reacts", "framing": "medium", "decor": f"a quiet {place}"}
    scene["staging"] = base | staging
    return scene


def make_script() -> dict[str, Any]:
    """Seven scenes, so seven drawings: lit characters and object, an empty place and whole pictures."""
    script = json.loads(json.dumps(EXAMPLE))
    script["scenes"] = [
        _scene("Edward fixe la plume.", ["edward"], "study", framing="close_up"),
        _scene("La place est vide.", [], "square", subject="scenery", action="none", framing="wide"),
        _scene("Wallis arrive enfin.", ["wallis"], "study", action="arrives"),
        _scene("La foule explose.", ["elizabeth"], "square", subject="group", action="cheers"),
        _scene("La plume attend.", [], "desk", subject="object", framing="close_up", object="a quill"),
        _scene("Baldwin traverse la place.", ["baldwin"], "square", action="moves"),
        _scene("Edward attend.", ["edward"], "study", subject="group", action="cheers"),
    ]
    return script


RECIPES = [
    "lit_character", "living_set", "lit_character", "living_scene", "lit_object", "lit_character", "living_scene",
]  # fmt: skip


def flat() -> Any:
    """A picture with nothing that could move: refused as a whole scene."""
    return np.full((d.H, d.W, 3), 90, np.uint8)


class FakeGemini:
    """Draws synthetic pictures by reading the prompt; counts and records every call (and pays for it)."""

    model = "fake-image"

    def __init__(self, settings: Settings, bad: dict[str, int] | None = None) -> None:
        self.settings = settings
        #: kind → how many first calls of this kind return a drawing that must be refused.
        self.bad = bad or {}
        self.calls: list[tuple[str, str, list[Path]]] = []
        self.manual_first: set[str] = set()
        #: Kinds whose call fails with an error (a technical failure, not a refused drawing).
        self.failing: set[str] = set()

    @staticmethod
    def kind(prompt: str) -> str:
        if "elements that could move" in prompt:
            return "scene"
        if "never a black silhouette" in prompt:
            return "lit_character"
        if "Only the object is shown" in prompt:
            return "lit_object"
        return "decor"

    @property
    def available(self) -> bool:
        return True

    def generate(self, prompt: str, target: Path, references: list[Path] | None = None) -> Path:
        kind = self.kind(prompt)
        self.calls.append((kind, prompt, list(references or [])))
        if kind in self.failing:
            raise RuntimeError("le service ne répond pas")
        tries = sum(1 for k, _, _ in self.calls if k == kind)
        analysis.save_png(target, flat() if tries <= self.bad.get(kind, 0) else d.decor())
        costs.record("gemini", PRICE, model=self.model, quantity={"images": 1.0}, settings=self.settings)
        return target

    def kinds(self) -> list[str]:
        return [k for k, _, _ in self.calls]


@pytest.fixture
def run(tmp_path: Path) -> tuple[Path, Path]:
    """A run folder with the reference images of the cast; returns (run_dir, visuals_dir)."""
    run_dir = tmp_path / "20261215_test"
    visuals = run_dir / "visuals"
    for character in EXAMPLE["cast"]:
        analysis.save_png(visuals / "cast" / f"{character['id']}.png", d.standing())
    return run_dir, visuals


def make(settings: Settings | None = None, bad: dict[str, int] | None = None) -> tuple[LayerGenerator, FakeGemini]:
    settings = settings or Settings()
    ai = FakeGemini(settings, bad)
    return LayerGenerator(settings, ai=ai), ai  # type: ignore[arg-type]


def journal(run_dir: Path) -> list[costs.CostEntry]:
    return costs.load_entries(run_dir / "costs.jsonl")


# --------------------------------------------------------------------------- plan and cost


def test_the_plan_counts_the_drawings_and_stays_under_three_per_scene(run: tuple[Path, Path]) -> None:
    _, visuals = run
    gen, ai = make()
    plan = gen.plan(make_script(), visuals)
    assert len(plan.new) == 7 and plan.reused == [] and plan.scenes == list(range(7))
    assert plan.per_scene == pytest.approx(7 / 7) and plan.per_scene <= 3
    assert plan.extra == 0, "one call per drawing since #275: the cost is exact"
    assert "de plus" not in plan.label()
    assert ai.calls == [], "a plan never draws"
    assert not (visuals / LAYERS_DIR).exists(), "a plan never writes"


def test_each_scene_has_its_own_drawing_even_in_the_same_place() -> None:
    gen, _ = make()
    specs, used, _ = gen.specs(make_script())
    assert used == list(range(7)) and [s.scenes for s in specs] == [{i} for i in range(7)]
    assert [s.kind for s in specs] == ["lit_character", "decor", "lit_character", "scene", "lit_object",
                                       "lit_character", "scene"]  # fmt: skip
    assert specs[2].prompt != specs[6].prompt, "scenes 3 and 7 are in the same study"
    assert LayerGenerator.recipes(Script.model_validate(make_script()), None) == RECIPES


def test_changing_one_scene_asks_for_one_drawing(run: tuple[Path, Path]) -> None:
    _, visuals = run
    make()[0].generate(make_script(), visuals)
    script = make_script()
    script["scenes"][2]["shot"]["frame"] = "Wallis closes the door behind her"
    gen, ai = make()
    assert gen.plan(script, visuals).new == ["lit:2"]
    gen.generate(script, visuals)
    assert ai.kinds() == ["lit_character"]


def test_the_light_side_alternates_unless_the_shot_gives_one() -> None:
    gen, _ = make()
    specs, _, _ = gen.specs(make_script())
    lit = [s for s in specs if s.kind in ("lit_character", "lit_object")]
    assert [s.side for s in lit] == ["left", "right", "left", "right"]
    assert all(f"on the {s.side} side only" in s.prompt for s in lit)
    script = make_script()
    script["scenes"][0]["shot"]["light"] = "a lamp on the right"
    script["scenes"][2]["shot"]["frame"] = "Wallis in the light of a window on the left"
    specs, _, _ = gen.specs(script)
    assert specs[0].side == "right" and specs[2].side == "left"


# --------------------------------------------------------------------------- generation, cost, reuse


@pytest.mark.slow
def test_everything_is_drawn_once_paid_once_and_nothing_is_paid_again_on_a_rerun(run: tuple[Path, Path]) -> None:
    run_dir, visuals = run
    gen, ai = make()
    with costs.context(run_dir, "visuals"):
        report = gen.generate(make_script(), visuals)
    assert len(report.drawn) == 7 and not report.refused and not report.failed
    assert len(ai.calls) == 7
    entries = journal(run_dir)
    assert len(entries) == 7 and sum(e.usd for e in entries) == pytest.approx(7 * PRICE)
    assert {e.step for e in entries} == {"visuals"}
    # a decor shared by three scenes is attributed to the first of them
    again, ai2 = make()
    with costs.context(run_dir, "visuals"):
        report2 = again.generate(make_script(), visuals)
    assert ai2.calls == [] and len(report2.reused) == 7 and report2.drawn == []
    assert len(journal(run_dir)) == 7
    assert again.plan(make_script(), visuals).new == []


@pytest.mark.slow
def test_the_index_has_relative_paths_and_the_marks_sit_next_to_the_drawings(run: tuple[Path, Path]) -> None:
    _, visuals = run
    gen, _ = make()
    gen.generate(make_script(), visuals)
    layers = visuals / LAYERS_DIR
    raw = (layers / "index.json").read_text(encoding="utf-8")
    assert str(visuals) not in raw and "/home" not in raw
    index = gen.load_index(visuals)
    assert all("/" not in e.file and (layers / e.file).exists() for e in index.layers.values())
    profile = index.layers["lit:2"]
    found = load_marks(layers, profile)
    assert found is not None and found.points["light"].x == 1.0
    assert (layers / "lit_2.marks.json").exists()
    assert load_marks(layers, index.layers["decor:1"]) is None
    assert not list(layers.glob("*.try*.png")), "no temporary drawing is left"


@pytest.mark.slow
def test_the_still_image_of_each_scene_is_composed_for_free(run: tuple[Path, Path]) -> None:
    run_dir, visuals = run
    gen, _ = make()
    with costs.context(run_dir, "visuals"):
        report = gen.generate(make_script(), visuals)
    assert report.composed == list(range(7))
    index = KeyframeGenerator.load_index(visuals)
    for i in range(7):
        path = visuals / f"scene_{i:02d}.png"
        assert path.exists() and layer.load_bgr(path).shape[:2] == (CANVAS.height, CANVAS.width)
        assert index.scenes[str(i)].kind == COMPOSED and index.scenes[str(i)].file == path.name
    # the key-frame step keeps a composed image: it does not draw it again
    entry = index.scenes["3"]
    assert KeyframeGenerator._keep(visuals, index.scenes, "3", "scene_03", "another-key", forced=False) is True
    assert entry.kind == COMPOSED
    assert len(journal(run_dir)) == 7, "composing costs nothing"
    # a second run composes nothing again
    again, _ = make()
    assert again.generate(make_script(), visuals).composed == []


def _playable(run_dir: Path) -> list[int]:
    from video_pipeline.engines.motion2d.render import two_d_scenes

    return two_d_scenes(run_dir, 7)


def _logs() -> tuple[list[str], int]:
    from loguru import logger

    lines: list[str] = []
    return lines, logger.add(lines.append, level="INFO", format="{message}")


@pytest.mark.slow
def test_a_scene_image_dropped_by_hand_wins_over_the_composed_one(run: tuple[Path, Path]) -> None:
    run_dir, visuals = run
    analysis.save_png(visuals / "scene_03.png", d.decor(5))
    before = (visuals / "scene_03.png").read_bytes()
    gen, _ = make()
    report = gen.generate(make_script(), visuals)
    assert 3 not in report.composed and (visuals / "scene_03.png").read_bytes() == before
    assert "3" not in KeyframeGenerator.load_index(visuals).scenes
    # #218 : the scene is still registered with its drawings, so the engine animates it
    registered = LayerGenerator.load_index(visuals).scenes["3"]
    assert registered.layers and registered.composed_key is None
    assert 3 in _playable(run_dir) and _playable(run_dir) == list(range(7))


@pytest.mark.slow
def test_a_generated_image_with_the_hash_it_was_recorded_with_is_replaced_and_the_scene_is_playable(
    run: tuple[Path, Path],
) -> None:
    run_dir, visuals = run
    analysis.save_png(visuals / "scene_03.png", d.decor(5))
    shown = KeyframeGenerator.load_index(visuals)
    shown.scenes["3"] = ImageEntry(
        key="k", file="scene_03.png", kind=GENERATED, sha256=sha256_file(visuals / "scene_03.png"), prompt="p"
    )
    KeyframeGenerator.save_index(visuals, shown)
    before = (visuals / "scene_03.png").read_bytes()
    report = make()[0].generate(make_script(), visuals)
    assert 3 in report.composed and (visuals / "scene_03.png").read_bytes() != before
    assert KeyframeGenerator.load_index(visuals).scenes["3"].kind == COMPOSED
    assert 3 in _playable(run_dir)


@pytest.mark.slow
@pytest.mark.parametrize("case", ["no entry", "different hash", "manual"])
def test_a_still_kept_for_any_reason_keeps_the_scene_playable_and_says_it_once(
    run: tuple[Path, Path], case: str
) -> None:
    run_dir, visuals = run
    analysis.save_png(visuals / "scene_00.png", d.decor(5))
    if case != "no entry":
        shown = KeyframeGenerator.load_index(visuals)
        digest = sha256_file(visuals / "scene_00.png")
        shown.scenes["0"] = ImageEntry(
            key="k",
            file="scene_00.png",
            kind=MANUAL if case == "manual" else GENERATED,
            sha256=digest if case == "manual" else "0" * 64,
            prompt="p",
        )
        KeyframeGenerator.save_index(visuals, shown)
    before = (visuals / "scene_00.png").read_bytes()
    lines, sink = _logs()
    try:
        make()[0].generate(make_script(), visuals)
        make()[0].generate(make_script(), visuals)  # a second run says nothing more
    finally:
        from loguru import logger

        logger.remove(sink)
    assert (visuals / "scene_00.png").read_bytes() == before, "the user's image is never touched"
    assert 0 in _playable(run_dir)
    kept = [m for m in lines if "image fixe conservée" in m]
    assert len(kept) == 1 and kept[0].startswith("scène 1 :") and "déposée à la main" in kept[0]


@pytest.mark.slow
def test_using_the_composed_image_moves_the_users_file_aside_and_changes_nothing_else(run: tuple[Path, Path]) -> None:
    run_dir, visuals = run
    analysis.save_png(visuals / "scene_03.png", d.decor(5))
    before = (visuals / "scene_03.png").read_bytes()
    gen, _ = make()
    gen.generate(make_script(), visuals)
    others = {i: (visuals / f"scene_{i:02d}.png").read_bytes() for i in range(7) if i != 3}
    moved = gen.use_composed(make_script(), visuals, 3)
    assert moved == ["scene_03.png"] and (visuals / "_remplacées" / "scene_03.png").read_bytes() == before
    entry = KeyframeGenerator.load_index(visuals).scenes["3"]
    assert entry.kind == COMPOSED and entry.sha256 == sha256_file(visuals / "scene_03.png")
    assert {i: (visuals / f"scene_{i:02d}.png").read_bytes() for i in others} == others
    assert gen.still_kept(visuals, 3) is None and 3 in _playable(run_dir)


def test_using_the_composed_image_is_refused_while_a_drawing_is_missing(run: tuple[Path, Path]) -> None:
    _, visuals = run
    analysis.save_png(visuals / "scene_03.png", d.decor(5))
    with pytest.raises(ValueError, match="Scène 4"):
        make()[0].use_composed(make_script(), visuals, 3)
    assert (visuals / "scene_03.png").exists() and not (visuals / "_remplacées").exists()


# --------------------------------------------------------------------------- the second try


@pytest.mark.slow
def test_a_refused_drawing_is_asked_once_kept_in_place_and_listed(run: tuple[Path, Path]) -> None:
    run_dir, visuals = run
    gen, ai = make(bad={"scene": 2})
    with costs.context(run_dir, "visuals"):
        report = gen.generate(make_script(), visuals)  # does not raise: a refusal is not a failure
    assert len(ai.calls) == 7, "one call per drawing, never a second try"
    assert sorted(report.refused) == ["scene:3", "scene:6"] and not report.failed
    assert len(journal(run_dir)) == 7 and sum(e.usd for e in journal(run_dir)) == pytest.approx(7 * PRICE)
    entry = gen.load_index(visuals).layers["scene:3"]
    assert entry.refused and (visuals / LAYERS_DIR / entry.file).exists(), "the drawing is in place"
    assert not (visuals / LAYERS_DIR / "_refusés").exists(), "nothing is set aside any more"
    assert sorted(f["scenes"] for f in report.flagged) == [[4], [7]] and all(f["reasons"] for f in report.flagged)


@pytest.mark.slow
def test_a_refused_drawing_is_neither_drawn_nor_paid_again_by_a_rerun(run: tuple[Path, Path]) -> None:
    run_dir, visuals = run
    gen, _ = make(bad={"scene": 9})
    with costs.context(run_dir, "visuals"):
        gen.generate(make_script(), visuals)
    assert gen.load_index(visuals).layers["scene:3"].refused
    paid = len(journal(run_dir))
    again, ai2 = make(bad={"scene": 9})
    with costs.context(run_dir, "visuals"):
        again.generate(make_script(), visuals)
    assert ai2.calls == [] and len(journal(run_dir)) == paid
    # a redraw on purpose is one new paid call
    third, ai3 = make(bad={"scene": 9})
    with costs.context(run_dir, "visuals"):
        third.generate(make_script(), visuals, redraw={"scene:3"})
    assert ai3.kinds() == ["scene"]


# --------------------------------------------------------------------------- drawings dropped by hand


@pytest.mark.slow
def test_a_drawing_dropped_by_the_user_wins_and_its_mark_is_computed(run: tuple[Path, Path]) -> None:
    run_dir, visuals = run
    layers = visuals / LAYERS_DIR
    analysis.save_png(layers / "lit_2.png", d.decor(2))
    gen, ai = make()
    with costs.context(run_dir, "visuals"):
        report = gen.generate(make_script(), visuals)
    assert len(ai.calls) == 6 and "lit:2" in report.manual
    entry = gen.load_index(visuals).layers["lit:2"]
    assert entry.origin == "manual" and load_marks(layers, entry) is not None
    analysis.save_png(layers / "lit_2.png", d.decor(4))  # replaced after the first run: also kept
    again, ai2 = make()
    again.generate(make_script(), visuals)
    assert ai2.calls == []


def test_old_runs_are_left_alone(run: tuple[Path, Path]) -> None:
    _, visuals = run
    script = make_script()
    for scene in script["scenes"]:
        scene.pop("staging")
    gen, ai = make()
    report = gen.generate(script, visuals)
    assert report.drawn == [] and ai.calls == [] and not (visuals / LAYERS_DIR).exists()
    assert gen.plan(script, visuals).new == []


@pytest.mark.slow
def test_a_lit_object_without_an_object_cannot_be_played_and_the_others_go_on(
    run: tuple[Path, Path],
) -> None:
    _, visuals = run
    script = make_script()
    script["scenes"][4]["staging"]["object"] = ""
    gen, _ = make()
    report = gen.generate(script, visuals)
    assert list(report.unplayable) == [4] and "objet" in report.unplayable[4]
    assert "object:4" not in gen.load_index(visuals).layers and len(report.drawn) == 6


@pytest.mark.slow
def test_a_missing_character_reference_fails_that_drawing_in_french_and_keeps_the_rest(run: tuple[Path, Path]) -> None:
    _, visuals = run
    (visuals / "cast" / "baldwin.png").unlink()
    gen, _ = make()
    with pytest.raises(RuntimeError, match="image de référence manquante : baldwin"):
        gen.generate(make_script(), visuals)
    assert "decor:1" in gen.load_index(visuals).layers


# --------------------------------------------------------------------------- automatic checks


def refusal_codes(kind: Any, img: Any) -> list[str]:
    return [r.code for r in checks.check_layer(kind, img)]


def test_only_a_whole_picture_with_nothing_to_move_is_refused() -> None:
    assert refusal_codes("decor", flat()) == refusal_codes("lit_character", flat()) == []
    assert refusal_codes("scene", flat()) == ["immobile"]


# --------------------------------------------------------------------------- marks


def test_the_light_mark_starts_on_the_side_of_the_light() -> None:
    assert marks.light_marks("left").points["light"].x == 0.0
    assert marks.light_marks("right").points["light"].x == 1.0


def test_a_clicked_mark_is_never_recomputed_and_a_weak_mark_asks_for_a_click() -> None:
    previous = Marks(
        points={"hip": Mark(x=0.1, y=0.2, confidence=0.1, source="click"), "knee": Mark(x=0.3, y=0.3, confidence=0.9)}
    )
    fresh = Marks(points={"hip": Mark(x=0.5, y=0.5, confidence=0.2), "knee": Mark(x=0.4, y=0.4, confidence=0.9)})
    merged = marks.merge(fresh, previous)
    assert merged.points["hip"].x == 0.1 and merged.points["hip"].source == "click"
    assert merged.points["knee"].x == 0.4
    weak = Marks(
        points={
            "a": Mark(x=0, y=0, confidence=0.39),
            "b": Mark(x=0, y=0, confidence=0.4),
            "c": Mark(x=0, y=0, confidence=0.0, source="click"),
        }
    )
    assert weak.untrusted() == ["a"]


@pytest.mark.slow
def test_a_click_survives_a_new_calculation_in_the_run(run: tuple[Path, Path]) -> None:
    _, visuals = run
    gen, _ = make()
    gen.generate(make_script(), visuals)
    layers = visuals / LAYERS_DIR
    entry = gen.load_index(visuals).layers["lit:0"]
    stored = load_marks(layers, entry)
    assert stored is not None
    stored.points["light"] = Mark(x=0.11, y=0.22, confidence=1.0, source="click")
    (layers / "lit_0.marks.json").write_text(stored.model_dump_json(), encoding="utf-8")
    entry.marks_key = None  # force the calculation again
    index = gen.load_index(visuals)
    index.layers["lit:0"] = entry
    gen.save_index(visuals, index)
    again, _ = make()
    again.generate(make_script(), visuals)
    kept = load_marks(layers, again.load_index(visuals).layers["lit:0"])
    assert kept is not None and kept.points["light"].x == 0.11 and kept.points["light"].source == "click"


# --------------------------------------------------------------------------- prompts and still image


def test_the_prompts_are_built_from_the_shot_without_green_nor_empty_ground() -> None:
    gen, _ = make()
    specs, _, _ = gen.specs(make_script())
    for spec in specs:
        low = spec.prompt.lower()
        assert "green screen" not in low and "#00ff00" not in low and "lower third" not in low
        assert "trigger" not in low
    decor = specs[1].prompt
    assert layer_prompts.NO_CHARACTER in decor and "No text" in decor
    assert "a quiet square" in decor and "Wide shot" in decor


def test_a_hand_written_image_prompt_is_honoured() -> None:
    script = make_script()
    script["scenes"][0]["image_prompt"] = "my own words"
    gen, _ = make()
    specs, _, _ = gen.specs(script)
    assert "my own words" in specs[0].prompt


@pytest.mark.slow
def test_the_composed_image_is_the_size_of_the_video() -> None:
    assert compose_still(d.decor()).shape == (CANVAS.height, CANVAS.width, 3)


# --------------------------------------------------------------------------- command and plan


def _write_run(run_dir: Path) -> None:
    (run_dir / "script.json").write_text(json.dumps(make_script(), ensure_ascii=False), encoding="utf-8")


def test_the_plan_of_the_command_shows_the_cost_range_and_draws_nothing(
    run: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    from video_pipeline.app.cli import build_parser, run_command

    run_dir, visuals = run
    _write_run(run_dir)
    args = build_parser().parse_args(["layers", str(run_dir), "--plan"])
    run_command(args, Settings())
    printed = capsys.readouterr().out
    assert "7 dessins" in printed and "0.47 à 0.47 $" in printed
    assert not (visuals / LAYERS_DIR).exists() and not (run_dir / "costs.jsonl").exists()


def test_the_command_draws_through_the_pipeline_under_the_run_lock(
    run: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    from video_pipeline.app.cli import build_parser, run_command

    run_dir, visuals = run
    _write_run(run_dir)
    ai = FakeGemini(Settings())
    monkeypatch.setattr("video_pipeline.engines.images.layers.generator.GeminiImageGenerator", lambda settings: ai)
    args = build_parser().parse_args(["layers", str(run_dir), "--scene", "3"])
    run_command(args, Settings())
    assert ai.kinds() == ["scene"]
    assert {e.step for e in journal(run_dir)} == {"visuals"} and len(journal(run_dir)) == 1
    assert (visuals / "scene_03.png").exists() and not (visuals / "scene_00.png").exists()


def test_launching_draws_then_renders_the_preview_of_each_scene_in_the_same_task(
    run: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    from video_pipeline.workflow.pipeline import Pipeline

    run_dir, _ = run
    _write_run(run_dir)
    ai = FakeGemini(Settings())
    monkeypatch.setattr("video_pipeline.engines.images.layers.generator.GeminiImageGenerator", lambda settings: ai)
    previews: list[int] = []
    monkeypatch.setattr(
        "video_pipeline.engines.montage.scene_render.render_preview", lambda s, r, n: previews.append(n) or r
    )
    Pipeline(Settings()).layers(run_dir, scenes={3}, then_preview=True)
    assert ai.kinds() == ["scene"] and previews == [3]


def test_a_failed_drawing_does_not_launch_the_preview(run: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    from video_pipeline.workflow.pipeline import Pipeline

    run_dir, _ = run
    _write_run(run_dir)
    ai = FakeGemini(Settings())
    ai.failing = set(EVERYTHING_FAILS)
    monkeypatch.setattr("video_pipeline.engines.images.layers.generator.GeminiImageGenerator", lambda settings: ai)
    previews: list[int] = []
    monkeypatch.setattr(
        "video_pipeline.engines.montage.scene_render.render_preview", lambda s, r, n: previews.append(n) or r
    )
    with pytest.raises(RuntimeError):
        Pipeline(Settings()).layers(run_dir, scenes={3}, then_preview=True)
    assert previews == []


# --------------------------------------------------------------------------- circuit breaker (#216)

EVERYTHING_REFUSED = {"scene": 99}
EVERYTHING_FAILS = {"decor", "lit_character", "lit_object", "scene"}


def test_refused_drawings_never_open_the_circuit_breaker(run: tuple[Path, Path]) -> None:
    run_dir, visuals = run
    settings = Settings()
    settings.visuals.max_workers = 1
    gen, ai = make(settings, bad=EVERYTHING_REFUSED)
    with costs.context(run_dir, "visuals"):
        report = gen.generate(make_script(), visuals)
    assert len(ai.calls) == 7 and not report.tripped and not report.failed
    assert len(journal(run_dir)) == 7
    assert sum(1 for entry in gen.load_index(visuals).layers.values() if entry.refused) == 2


def test_the_circuit_breaker_stops_the_calls_after_four_technical_failures(run: tuple[Path, Path]) -> None:
    run_dir, visuals = run
    settings = Settings()
    settings.visuals.max_workers = 1
    gen, ai = make(settings)
    ai.failing = set(EVERYTHING_FAILS)
    with costs.context(run_dir, "visuals"), pytest.raises(RuntimeError) as e:
        gen.generate(make_script(), visuals)
    assert len(ai.calls) == 4, "4 failed calls, then nothing more"
    assert "Arrêt après 4 dessins" in str(e.value)


def test_a_rerun_does_not_pay_again_what_was_done_or_flagged(run: tuple[Path, Path]) -> None:
    run_dir, visuals = run
    settings = Settings()
    settings.visuals.max_workers = 1
    gen, ai = make(settings, bad=EVERYTHING_REFUSED)
    with costs.context(run_dir, "visuals"):
        gen.generate(make_script(), visuals)
    again, ai2 = make(settings, bad=EVERYTHING_REFUSED)
    with costs.context(run_dir, "visuals"):
        again.generate(make_script(), visuals)
    assert len(ai.calls) == 7 and ai2.calls == []


@pytest.mark.slow
def test_the_report_names_the_flagged_drawings_and_the_progress_is_sent(run: tuple[Path, Path]) -> None:
    from video_pipeline.core import events

    _, visuals = run
    seen: list[dict[str, Any]] = []
    settings = Settings()
    settings.visuals.max_workers = 1
    gen, _ = make(settings, bad={"scene": 9})
    with events.listening(seen.append):
        gen.generate(make_script(), visuals)
    report = next(e for e in reversed(seen) if e["type"] == "layers_report")
    assert report["refused_scenes"] == [4, 7] and report["drawn"] == 7 and report["tripped"] is False
    assert sorted(f["id"] for f in report["flagged"]) == ["scene:3", "scene:6"]
    steps = [
        e["detail"]
        for e in seen
        if e["type"] == "progress" and e.get("step") == "visuals" and e.get("phase") == "drawing"
    ]
    assert steps and steps[-1].startswith("dessin ") and " / " in steps[-1]
    assert any(e.get("phase") == "compose" for e in seen if e["type"] == "progress")
    drawings = {e["scene"]: e["status"] for e in seen if e["type"] == "scene" and isinstance(e["scene"], str)}
    assert drawings["scene:3"] == "done", "each drawing says started then done (#272)"


# --------------------------------------------------------------------------- one drawing per scene (#382)


def test_every_prompt_is_sent_with_the_portrait_and_anatomy_rules(tmp_path: Path, monkeypatch: Any) -> None:
    gemini = GeminiImageGenerator(Settings(gemini_api_key="x"))
    sent: list[str] = []

    def request(parts: list[dict[str, Any]]) -> dict[str, Any]:
        sent.append(parts[-1]["text"])
        raise RuntimeError("stop")

    monkeypatch.setattr(gemini, "_request", request)
    specs, _, _ = LayerGenerator(Settings()).specs(make_script())
    for spec in specs:
        with pytest.raises(RuntimeError):
            gemini.generate(spec.prompt, tmp_path / "picture.png")
    assert len(sent) == len(specs) == 7
    for prompt in sent:
        assert ANATOMY_RULE in prompt and PORTRAIT_RULE in prompt
        assert not re.search(r"green screen|#00ff00|empty ground|trigger", prompt, re.IGNORECASE), prompt


def test_the_removed_screen_is_gone_from_the_code_and_the_prompts() -> None:
    root = Path(__file__).resolve().parents[1]
    removed = re.compile(
        r"green screen|fond vert|decor_id|lit_default|reused_in|size[-_]sheet|trigger_instant"
        r"|[\"'](presence|entrance)[\"']",
        re.IGNORECASE,
    )
    files = [p for d in ("src", "prompts", "frontend/src") for p in (root / d).rglob("*")]
    for path in (p for p in files if p.suffix in {".py", ".txt", ".ts", ".tsx", ".css"}):
        found = removed.search(path.read_text(encoding="utf-8"))
        assert found is None, f"{path.relative_to(root)}: {found}"
