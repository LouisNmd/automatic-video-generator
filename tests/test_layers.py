"""The layer drawings of the 2D engine (#179): checks, marks, generator with a fake Gemini. No network."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("cv2")

import numpy as np

from video_pipeline import costs
from video_pipeline.config import Settings
from video_pipeline.layers import analysis, checks, marks
from video_pipeline.layers import prompts as layer_prompts
from video_pipeline.layers.compose import CANVAS, compose_still
from video_pipeline.layers.generator import LAYERS_DIR, LayerGenerator, load_marks
from video_pipeline.layers.models import CONFIDENCE_THRESHOLD, Mark, Marks
from video_pipeline.visuals import KeyframeGenerator
from video_pipeline.visuals.images import sha256
from video_pipeline.visuals.models import COMPOSED, GENERATED, MANUAL, ImageEntry

from . import test_layers_drawings as d

EXAMPLE: dict[str, Any] = json.loads(Path("examples/script_example.json").read_text(encoding="utf-8"))
PRICE = 0.067


# --------------------------------------------------------------------------- the script of the tests


def _scene(text: str, trigger: str, characters: list[str], decor_id: str, **staging: Any) -> dict[str, Any]:
    scene = json.loads(json.dumps(EXAMPLE["scenes"][0]))
    scene["text"] = text
    scene["emphasis"] = None
    scene["claims"] = []
    scene["shot"]["characters"] = characters
    base = {
        "subject": "character",
        "action": "reacts",
        "framing": "medium",
        "trigger": trigger,
        "decor": f"a quiet {decor_id} with nothing in it",
        "decor_id": decor_id,
    }
    scene["staging"] = base | staging
    return scene


def make_script() -> dict[str, Any]:
    """Seven scenes, one per recipe, sharing three decors: 14 drawings, 2 per scene on average."""
    script = json.loads(json.dumps(EXAMPLE))
    script["scenes"] = [
        _scene("Edward fixe la plume.", "plume", ["edward"], "study", framing="close_up"),  # closeup
        _scene("La place est vide.", "place", [], "square", subject="scenery", action="none", framing="wide"),
        _scene("Wallis arrive enfin.", "arrive", ["wallis"], "study", action="arrives"),  # entrance
        _scene("Baldwin traverse la place.", "traverse", ["baldwin"], "square", action="moves"),  # crossing
        _scene(
            "Elle glisse le bulletin.",
            "bulletin",
            [],
            "desk",
            subject="object",
            action="manipulates",
            framing="close_up",
            object="a folded paper ballot",
            target="the wooden desk",
        ),  # gesture
        _scene("La foule explose.", "explose", ["elizabeth"], "square", subject="group", action="cheers"),  # crowd
        _scene("Edward attend.", "attend", ["edward"], "study"),  # presence
    ]
    return script


class FakeGemini:
    """Draws synthetic pictures by reading the prompt; counts and records every call (and pays for it)."""

    model = "fake-image"

    def __init__(self, settings: Settings, bad: dict[str, int] | None = None) -> None:
        self.settings = settings
        #: kind → how many first calls of this kind return a drawing that must be refused.
        self.bad = bad or {}
        self.calls: list[tuple[str, str, list[Path]]] = []
        self.manual_first: set[str] = set()

    @staticmethod
    def kind(prompt: str) -> str:
        if "both eyes are closed" in prompt:
            return "face_closed"
        if "lets go of what it held" in prompt:
            return "hand_open"
        if "is now on" in prompt:
            return "decor_object"
        if "Strict side profile, full body, caught mid-stride" in prompt:
            return "walker"
        if "from the chest up" in prompt:
            return "face"
        if "single hand" in prompt:
            return "hand_held"
        if "of a crowd" in prompt:
            return "crowd"
        if "just arriving" in prompt:
            return "profile"
        if "standing" in prompt:
            return "standing"
        return "decor"

    @property
    def available(self) -> bool:
        return True

    def generate(self, prompt: str, target: Path, references: list[Path] | None = None) -> Path:
        kind = self.kind(prompt)
        self.calls.append((kind, prompt, list(references or [])))
        tries = sum(1 for k, _, _ in self.calls if k == kind)
        ruined = tries <= self.bad.get(kind, 0)
        pictures = {
            "walker": d.walker,
            "face": lambda: d.face(True),
            "face_closed": lambda: d.face(False),
            "hand_held": lambda: d.hand(True),
            "hand_open": lambda: d.hand(False),
            "decor": d.decor,
            "decor_object": d.decor_with,
            "crowd": d.crowd_row,
            "profile": d.standing,
            "standing": d.standing,
        }
        img = d.decor(3) if ruined and kind != "decor" else pictures[kind]()
        if ruined and kind == "decor":
            img = d.walker()  # a decor that kept its green background
        analysis.save_png(target, img)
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
    assert len(plan.new) == 14 and plan.reused == [] and plan.scenes == list(range(7))
    assert plan.per_scene == 2.0 <= 3
    assert plan.extra == 14
    assert "jusqu'à 14 dessins de plus" in plan.label()
    assert ai.calls == [], "a plan never draws"
    assert not (visuals / LAYERS_DIR).exists(), "a plan never writes"


def test_a_decor_is_drawn_once_for_every_scene_that_names_it() -> None:
    gen, _ = make()
    specs, _, _ = gen.specs(make_script())
    decors = [s for s in specs if s.kind == "decor"]
    assert sorted(s.id for s in decors) == ["decor:desk", "decor:square", "decor:study"]
    study = next(s for s in decors if s.id == "decor:study")
    assert study.scenes == {0, 2, 6}


def test_each_recipe_asks_for_the_drawings_of_the_table(run: tuple[Path, Path]) -> None:
    gen, _ = make()
    specs, _, _ = gen.specs(make_script())
    by_scene: dict[int, list[str]] = {i: [] for i in range(7)}
    for s in specs:
        for i in s.scenes:
            by_scene[i].append(s.kind)
    by_scene = {i: sorted(kinds) for i, kinds in by_scene.items()}
    assert by_scene[0] == sorted(["face", "face_closed", "decor"])
    assert by_scene[1] == ["decor"]
    assert by_scene[2] == sorted(["profile", "decor"])
    assert by_scene[3] == sorted(["walker", "decor"])
    assert by_scene[4] == sorted(["decor", "decor_object", "hand_held", "hand_open"])
    assert by_scene[5] == sorted(["crowd", "crowd", "standing", "decor"])
    assert by_scene[6] == sorted(["standing", "decor"])


# --------------------------------------------------------------------------- generation, cost, reuse


@pytest.mark.slow
def test_everything_is_drawn_once_paid_once_and_nothing_is_paid_again_on_a_rerun(run: tuple[Path, Path]) -> None:
    run_dir, visuals = run
    gen, ai = make()
    with costs.context(run_dir, "visuals"):
        report = gen.generate(make_script(), visuals)
    assert len(report.drawn) == 14 and not report.refused and not report.failed
    assert len(ai.calls) == 14
    entries = journal(run_dir)
    assert len(entries) == 14 and sum(e.usd for e in entries) == pytest.approx(14 * PRICE)
    assert {e.step for e in entries} == {"visuals"}
    # a decor shared by three scenes is attributed to the first of them
    again, ai2 = make()
    with costs.context(run_dir, "visuals"):
        report2 = again.generate(make_script(), visuals)
    assert ai2.calls == [] and len(report2.reused) == 14 and report2.drawn == []
    assert len(journal(run_dir)) == 14
    assert again.plan(make_script(), visuals).new == []


@pytest.mark.slow
def test_pairs_take_the_first_drawing_as_reference_and_ask_for_one_single_change(run: tuple[Path, Path]) -> None:
    _, visuals = run
    gen, ai = make()
    gen.generate(make_script(), visuals)
    layers = visuals / LAYERS_DIR
    closed = next(c for c in ai.calls if c[0] == "face_closed")
    assert layers / "face_edward.png" in closed[2] and closed[1].startswith(
        "Redraw this exact image with one single change"
    )
    assert "Same position, same size, same outlines, same colours, same background." in closed[1]
    held = next(c for c in ai.calls if c[0] == "hand_held")
    assert any(p.name.startswith("decor_desk_folded_paper_ballot") for p in held[2]), (
        "the object is seen as in the decor"
    )
    assert "from the same angle" in held[1]
    assert (visuals / "cast" / "edward.png") in next(c for c in ai.calls if c[0] == "face")[2]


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
    walker = index.layers["walker:baldwin"]
    found = load_marks(layers, walker)
    assert found is not None and found.points["hip"].x < 1 and (layers / "walker_baldwin.marks.json").exists()
    assert load_marks(layers, index.layers["face:edward"]) is not None
    assert load_marks(layers, index.layers["hand:folded-paper-ballot"]) is not None
    assert load_marks(layers, index.layers["decor:study"]) is None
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
        assert path.exists() and analysis.load_bgr(path).shape[:2] == (CANVAS.height, CANVAS.width)
        assert index.scenes[str(i)].kind == COMPOSED and index.scenes[str(i)].file == path.name
    # the key-frame step keeps a composed image: it does not draw it again
    entry = index.scenes["3"]
    assert KeyframeGenerator._keep(visuals, index.scenes, "3", "scene_03", "another-key", forced=False) is True
    assert entry.kind == COMPOSED
    assert len(journal(run_dir)) == 14, "composing costs nothing"
    # a second run composes nothing again
    again, _ = make()
    assert again.generate(make_script(), visuals).composed == []


def _playable(run_dir: Path) -> list[int]:
    from video_pipeline.motion2d.render import two_d_scenes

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
        key="k", file="scene_03.png", kind=GENERATED, sha256=sha256(visuals / "scene_03.png"), prompt="p"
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
        digest = sha256(visuals / "scene_00.png")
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
    assert entry.kind == COMPOSED and entry.sha256 == sha256(visuals / "scene_03.png")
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
def test_a_refused_drawing_is_asked_again_once_with_the_reason_and_both_calls_are_paid(run: tuple[Path, Path]) -> None:
    run_dir, visuals = run
    gen, ai = make(bad={"standing": 1})
    with costs.context(run_dir, "visuals"):
        report = gen.generate(make_script(), visuals)
    assert not report.refused and len(ai.calls) == 15
    standing_calls = [c for c in ai.calls if c[0] == "standing"]
    assert len(standing_calls) == 3, "edward and elizabeth, and the second try of the first one"
    retry = next(c[1] for c in standing_calls if "refused for this reason" in c[1])
    assert "refused for this reason" in retry and "green" in retry
    assert len(journal(run_dir)) == 15 and sum(e.usd for e in journal(run_dir)) == pytest.approx(15 * PRICE)
    assert gen.load_index(visuals).layers["standing:elizabeth"].refusals == []


@pytest.mark.slow
def test_a_second_refusal_stops_there_shows_the_drawing_and_is_not_paid_again(run: tuple[Path, Path]) -> None:
    run_dir, visuals = run
    gen, ai = make(bad={"walker": 9})
    with costs.context(run_dir, "visuals"), pytest.raises(RuntimeError, match="walker:baldwin"):
        gen.generate(make_script(), visuals)
    assert ai.kinds().count("walker") == 2, "one call and one second try, never a third"
    entry = gen.load_index(visuals).layers["walker:baldwin"]
    assert entry.refused and "fond vert" in " ".join(entry.refusals)
    assert (visuals / LAYERS_DIR / entry.file).exists(), "the refused drawing is kept to be shown"
    paid = len(journal(run_dir))
    # a rerun neither draws it again nor pays: it waits for the user
    again, ai2 = make(bad={"walker": 9})
    with costs.context(run_dir, "visuals"), pytest.raises(RuntimeError):
        again.generate(make_script(), visuals)
    assert "walker" not in ai2.kinds() and len(journal(run_dir)) == paid
    assert again.plan(make_script(), visuals).waiting == ["walker:baldwin"]
    # a redraw on purpose is a new paid call, with one second try again
    third, ai3 = make(bad={"walker": 9})
    with costs.context(run_dir, "visuals"), pytest.raises(RuntimeError):
        third.generate(make_script(), visuals, redraw={"walker:baldwin"})
    assert ai3.kinds().count("walker") == 2


@pytest.mark.slow
def test_a_refused_first_drawing_of_a_pair_blocks_the_second(run: tuple[Path, Path]) -> None:
    _, visuals = run
    gen, ai = make(bad={"face": 9})
    with pytest.raises(RuntimeError) as e:
        gen.generate(make_script(), visuals)
    assert "face_closed" not in ai.kinds()
    assert "face:edward:closed" in str(e.value) and "en attente de son dessin de base" in str(e.value)
    assert not (visuals / "scene_00.png").exists(), "a scene with a refused drawing has no composed image"


@pytest.mark.slow
def test_a_walker_that_cannot_be_separated_becomes_a_paper_cutout_without_a_second_try(run: tuple[Path, Path]) -> None:
    _, visuals = run
    gen, ai = make()
    ai.generate  # noqa: B018 - the fake is replaced below by one that draws a long dress
    original = d.walker

    class Dress(FakeGemini):
        def generate(self, prompt: str, target: Path, references: list[Path] | None = None) -> Path:
            if self.kind(prompt) == "walker":
                self.calls.append(("walker", prompt, []))
                analysis.save_png(target, d.walker(dress=True))
                return target
            return super().generate(prompt, target, references)

    settings = Settings()
    ai2 = Dress(settings)
    report = LayerGenerator(settings, ai=ai2).generate(make_script(), visuals)  # type: ignore[arg-type]
    assert ai2.kinds().count("walker") == 1 and not report.refused
    found = load_marks(visuals / LAYERS_DIR, gen.load_index(visuals).layers["walker:baldwin"])
    assert found is not None and found.flags["paper_cutout"] is True and found.confidence == 0.0
    assert original is d.walker


# --------------------------------------------------------------------------- drawings dropped by hand


@pytest.mark.slow
def test_a_drawing_dropped_by_the_user_wins_and_its_marks_are_computed(run: tuple[Path, Path]) -> None:
    run_dir, visuals = run
    layers = visuals / LAYERS_DIR
    analysis.save_png(layers / "walker_baldwin.png", d.walker(shift=20))
    gen, ai = make()
    with costs.context(run_dir, "visuals"):
        report = gen.generate(make_script(), visuals)
    assert "walker" not in ai.kinds() and "walker:baldwin" in report.manual
    entry = gen.load_index(visuals).layers["walker:baldwin"]
    assert entry.origin == "manual"
    found = load_marks(layers, entry)
    assert found is not None and found.points["crotch"].x == pytest.approx((300 + 20) / d.W, abs=0.03)
    # an image replaced after the first run is also kept and its marks recomputed
    analysis.save_png(layers / "walker_baldwin.png", d.walker(shift=-30))
    again, ai2 = make()
    again.generate(make_script(), visuals)
    assert "walker" not in ai2.kinds()
    moved = load_marks(layers, again.load_index(visuals).layers["walker:baldwin"])
    assert moved is not None and moved.points["crotch"].x < found.points["crotch"].x


@pytest.mark.slow
def test_a_drawing_dropped_in_the_middle_of_a_pair_is_the_reference_of_the_second(run: tuple[Path, Path]) -> None:
    _, visuals = run
    layers = visuals / LAYERS_DIR
    analysis.save_png(layers / "face_edward.png", d.face(True))
    gen, ai = make()
    gen.generate(make_script(), visuals)
    assert "face" not in ai.kinds()
    closed = next(c for c in ai.calls if c[0] == "face_closed")
    assert layers / "face_edward.png" in closed[2]
    # the user replaces the first drawing: the second is drawn again from the new one (paid, announced by the plan)
    analysis.save_png(layers / "face_edward.png", d.face(True, shift=4))
    again, _ = make()
    assert "face:edward:closed" in again.plan(make_script(), visuals).new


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
def test_a_scene_that_needs_a_character_and_has_none_cannot_be_played_and_the_others_go_on(
    run: tuple[Path, Path],
) -> None:
    _, visuals = run
    script = make_script()
    script["scenes"][3]["shot"]["characters"] = []
    gen, _ = make()
    report = gen.generate(script, visuals)
    assert list(report.unplayable) == [3] and "personnage" in report.unplayable[3]
    assert "walker:baldwin" not in gen.load_index(visuals).layers and len(report.drawn) == 13


@pytest.mark.slow
def test_a_missing_character_reference_fails_that_drawing_in_french_and_keeps_the_rest(run: tuple[Path, Path]) -> None:
    _, visuals = run
    (visuals / "cast" / "baldwin.png").unlink()
    gen, _ = make()
    with pytest.raises(RuntimeError, match="image de référence manquante : baldwin"):
        gen.generate(make_script(), visuals)
    assert "decor:square" in gen.load_index(visuals).layers


# --------------------------------------------------------------------------- automatic checks


def refusal_codes(kind: Any, img: Any) -> list[str]:
    return [r.code for r in checks.check_layer(kind, img)]


def test_good_drawings_are_accepted() -> None:
    assert refusal_codes("walker", d.walker()) == []
    assert refusal_codes("standing", d.standing()) == []
    assert refusal_codes("face", d.face()) == []
    assert refusal_codes("hand_held", d.hand(True)) == []
    assert refusal_codes("crowd", d.crowd_row()) == []
    assert refusal_codes("decor", d.decor()) == []


def test_a_background_that_is_not_green_is_refused_with_its_reason() -> None:
    refusals = checks.check_layer("standing", d.decor())
    assert [r.code for r in refusals] == ["fond"] and refusals[0].french == "fond vert absent ou non uni"
    assert "flat pure green" in refusals[0].english


def test_a_background_that_is_not_flat_is_refused() -> None:
    img = d.standing()
    img[::2, :] = (60, 255, 60)  # greener than... but not flat: stripes of another green
    img[1::3, :] = (110, 255, 110)
    assert "fond" in refusal_codes("standing", img)


def test_two_separate_elements_are_refused() -> None:
    img = d.standing()
    img[300:600, 20:120] = d.CLOTH
    assert "elements" in refusal_codes("standing", img)
    assert "elements" not in refusal_codes("crowd", img), "a crowd is made of several people"


def test_a_drawing_cut_by_the_edge_is_refused_except_where_it_may_be() -> None:
    cut = d.standing()
    cut[:, :60] = d.CLOTH
    refusals = checks.check_layer("standing", cut)
    assert any(r.code == "bord" and "gauche" in r.french for r in refusals)
    assert refusal_codes("face", d.face()) == [], "the bottom of a bust may touch the edge"
    top_cut = d.hand(True)
    assert refusal_codes("hand_held", top_cut) == [], "the top of an arm may touch the edge"
    bottom_cut = d.hand(True)
    bottom_cut[-80:, 230:310] = d.CLOTH
    assert any("bas" in r.french for r in checks.check_layer("hand_held", bottom_cut))


def test_a_walker_without_empty_space_between_the_legs_is_a_paper_cutout() -> None:
    refusals = checks.check_layer("walker", d.walker(dress=True))
    assert [(r.code, r.soft) for r in refusals] == [("jambes", True)]
    assert "papier découpé" in refusals[0].french


def test_a_walker_wider_than_tall_is_a_paper_cutout() -> None:
    img = d.green()
    d.cv2.rectangle(img, (40, 400), (500, 700), d.CLOTH, -1)
    refusals = checks.check_layer("walker", img)
    assert [(r.code, r.soft) for r in refusals] == [("aspect", True)]


def test_a_decor_that_kept_a_green_background_is_refused() -> None:
    assert [r.code for r in checks.check_layer("decor", d.walker())] == ["fond"]


def test_a_pair_with_the_wrong_change_is_refused_with_the_reason() -> None:
    eyes = ("face_closed", d.face(True))
    assert [r.code for r in checks.check_pair(eyes[0], eyes[1], d.face(False))] == []
    assert [r.code for r in checks.check_pair("face_closed", d.face(True), d.face(True))] == ["identique"]
    assert [r.code for r in checks.check_pair("face_closed", d.face(True), d.standing())] == ["trop"]
    assert [r.code for r in checks.check_pair("face_closed", d.face(True), d.face(True)[:-10])] == ["taille"]
    moved = d.face(False)
    moved[200:224, 40:64] = (0, 0, 200)  # another change, far from the eyes, small
    refusals = checks.check_pair("face_closed", d.face(True), moved)
    assert "reste" in [r.code for r in refusals]
    assert "same position" in refusals[0].english.lower()


def test_the_thumb_must_stay_where_it_is_between_the_two_hands() -> None:
    assert checks.check_pair("hand_open", d.hand(True), d.hand(False)) == []
    assert checks.thumb_mask(d.hand(True), d.hand(False)).sum() > 0
    # A hand redrawn elsewhere keeps nothing in place: refused (the check only sees a hand that moved as a whole).
    moved = np.roll(d.hand(False), 150, axis=1)
    assert checks.check_pair("hand_open", d.hand(True), moved) != []


def test_the_empty_decor_pair_is_checked_like_the_others() -> None:
    assert checks.check_pair("decor_object", d.decor(), d.decor_with()) == []
    assert [r.code for r in checks.check_pair("decor_object", d.decor(), d.decor())] == ["identique"]


# --------------------------------------------------------------------------- marks


def test_the_walker_marks_follow_the_proportions_of_the_prototype() -> None:
    layer = checks.matte_of(d.walker())
    found = marks.walker_marks(layer)
    height = d.WALKER_GROUND - d.WALKER_TOP
    crotch = found.points["crotch"]
    assert crotch.y * d.H == pytest.approx(d.WALKER_CROTCH_Y, abs=20)
    hip = found.points["hip"]
    expected_hip = (crotch.y * d.H - 0.149 * height + d.WALKER_GROUND - 0.434 * height) / 2
    assert hip.y * d.H == pytest.approx(expected_hip, abs=2)
    ankle = found.points["ankle"]
    assert ankle.y * d.H == pytest.approx(d.WALKER_GROUND - 0.098 * height, abs=2)
    knee = found.points["knee"]
    assert knee.y * d.H == pytest.approx(hip.y * d.H + 0.36 * (d.WALKER_GROUND - hip.y * d.H), abs=2)
    assert hip.y < knee.y < ankle.y
    leg = found.values["leg"]
    assert 0.74 * leg <= found.values["step"] <= 0.91 * leg
    assert found.flags == {"paper_cutout": False, "accessory": False, "free_hands": False} or not found.flags.get(
        "paper_cutout"
    )
    assert found.confidence >= CONFIDENCE_THRESHOLD


def test_the_marks_are_the_same_every_time() -> None:
    layer = checks.matte_of(d.walker())
    assert marks.walker_marks(layer).model_dump() == marks.walker_marks(layer).model_dump()
    a, b = d.face(True), d.face(False)
    assert marks.face_marks(a, b).model_dump() == marks.face_marks(a, b).model_dump()


def test_a_walker_that_cannot_be_separated_has_no_leg_marks_and_no_confidence() -> None:
    found = marks.walker_marks(checks.matte_of(d.walker(dress=True)))
    assert found.flags["paper_cutout"] is True and found.confidence == 0.0
    assert "crotch" not in found.points and "ground" in found.points


def test_the_eyes_and_the_neck_come_from_the_pair() -> None:
    found = marks.face_marks(d.face(True), d.face(False))
    left, right = found.points["eye_left"], found.points["eye_right"]
    assert left.x * d.W == pytest.approx(200, abs=6) and right.x * d.W == pytest.approx(340, abs=6)
    assert left.y * d.H == pytest.approx(640, abs=6)
    distance = (right.x - left.x) * d.W
    neck = found.points["neck"]
    assert neck.y * d.H == pytest.approx(640 + 2 * distance, abs=8) and neck.x * d.W == pytest.approx(270, abs=6)
    assert found.confidence > CONFIDENCE_THRESHOLD


def test_eyes_that_cannot_be_found_ask_for_a_click() -> None:
    found = marks.face_marks(d.face(True), d.face(True))
    assert found.confidence == 0.0 and found.flags["eyes"] is False


def test_the_ears_of_an_animal_give_the_head_and_the_neck() -> None:
    found = marks.animal_marks(checks.matte_of(d.cat_bust()), profile=False)
    assert found.flags["ears"] is True
    left, right = found.points["ear_left"], found.points["ear_right"]
    assert left.x * d.W == pytest.approx(140, abs=10) and right.x * d.W == pytest.approx(400, abs=10)
    distance = (right.x - left.x) * d.W
    assert found.points["neck"].y * d.H == pytest.approx(400 + 1.22 * distance, abs=12)
    assert found.points["head"].y * d.H == pytest.approx(400 + 0.66 * distance, abs=12)


def test_a_silhouette_without_ears_gives_no_confidence() -> None:
    found = marks.animal_marks(checks.matte_of(d.standing()), profile=False)
    assert found.flags["ears"] is False and found.confidence == 0.0


@pytest.mark.slow
def test_the_object_its_target_and_its_tilt_come_from_the_differences() -> None:
    found = marks.gesture_marks(d.hand(True), d.hand(False), d.decor(), d.decor_with((230, 760, 330, 820)))
    assert found.flags["object"] and found.flags["target"] and found.flags["thumb"]
    target = found.points["target_center"]
    assert target.x * d.W == pytest.approx(280, abs=8) and target.y * d.H == pytest.approx(790, abs=8)
    assert found.points["target_base"].y * d.H == pytest.approx(820, abs=8)
    assert found.points["object_in_hand"].y * d.H == pytest.approx(415, abs=25)
    assert abs(found.values["tilt"]) <= 45 and 0 <= found.values["tilt_overlap"] <= 1


def test_the_object_zone_is_the_difference_between_the_two_decors() -> None:
    # The shadow rule is ported from the prototype but needs real drawings to be judged (see the PR).
    changed, obj, confidence = marks._object_zone(d.decor(), d.decor_with((230, 760, 330, 820)))
    ys, xs = np.where(obj)
    assert (xs.min(), xs.max(), ys.min(), ys.max()) == pytest.approx((230, 330, 760, 820), abs=6)
    assert changed.sum() >= obj.sum() and 0 < confidence <= 1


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
    entry = gen.load_index(visuals).layers["face:edward"]
    stored = load_marks(layers, entry)
    assert stored is not None
    stored.points["eye_left"] = Mark(x=0.11, y=0.22, confidence=1.0, source="click")
    (layers / "face_edward.marks.json").write_text(stored.model_dump_json(), encoding="utf-8")
    entry.marks_key = None  # force the calculation again
    gen.save_index(
        visuals,
        gen.load_index(visuals).model_copy(update={"layers": {**gen.load_index(visuals).layers, "face:edward": entry}}),
    )
    again, _ = make()
    again.generate(make_script(), visuals)
    kept = load_marks(layers, again.load_index(visuals).layers["face:edward"])
    assert kept is not None and kept.points["eye_left"].x == 0.11 and kept.points["eye_left"].source == "click"


# --------------------------------------------------------------------------- prompts and still image


def test_the_prompts_carry_the_fixed_texts_of_the_project() -> None:
    from video_pipeline.script_models import Script

    script = Script.model_validate(EXAMPLE)
    walker = layer_prompts.walker("STYLE", script, script.cast[0])
    assert walker.endswith(layer_prompts.GREEN_RULE) and layer_prompts.WALKER_RULE in walker
    assert (
        "#00FF00" in layer_prompts.GREEN_RULE and "Nothing in the drawn elements is green" in layer_prompts.GREEN_RULE
    )
    carrying = layer_prompts.walker("STYLE", script, script.cast[0], carrying="a walking cane")
    assert "carries a walking cane" in carrying and "both hands are open" not in carrying
    child = layer_prompts.walker("STYLE", script, script.cast[3])
    assert "drawn smaller" not in layer_prompts.walker("STYLE", script, script.cast[0])
    assert child
    assert "No character" in layer_prompts.decor("STYLE", script, script.scenes[0].staging)  # type: ignore[arg-type]
    assert "refused for this reason: no green" in layer_prompts.with_reason("P", ["no green"])


@pytest.mark.slow
def test_every_recipe_composes_an_image_of_the_video_size() -> None:
    drawings: dict[str, Any] = {
        "decor": d.decor(),
        "decor_object": d.decor_with(),
        "walker": d.walker(),
        "profile": d.standing(),
        "standing": d.standing(),
        "face": d.face(),
        "crowd_far": d.crowd_row(),
        "crowd_near": d.crowd_row(),
    }
    for recipe in ("crossing", "crowd", "entrance", "closeup", "gesture", "living_set", "presence"):
        frame = compose_still(recipe, "medium", drawings)  # type: ignore[arg-type]
        assert frame.shape == (CANVAS.height, CANVAS.width, 3)
    with pytest.raises(KeyError):
        compose_still("closeup", "close_up", {"decor": d.decor()})


# --------------------------------------------------------------------------- command and plan


def _write_run(run_dir: Path) -> None:
    (run_dir / "script.json").write_text(json.dumps(make_script(), ensure_ascii=False), encoding="utf-8")


def test_the_plan_of_the_command_shows_the_cost_range_and_draws_nothing(
    run: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    from video_pipeline.main import build_parser, run_command

    run_dir, visuals = run
    _write_run(run_dir)
    args = build_parser().parse_args(["layers", str(run_dir), "--plan"])
    run_command(args, Settings())
    printed = capsys.readouterr().out
    assert "14 dessins en calques" in printed and "0.94 à 1.88 $" in printed
    assert not (visuals / LAYERS_DIR).exists() and not (run_dir / "costs.jsonl").exists()


def test_the_command_draws_through_the_pipeline_under_the_run_lock(
    run: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    from video_pipeline.main import build_parser, run_command

    run_dir, visuals = run
    _write_run(run_dir)
    ai = FakeGemini(Settings())
    monkeypatch.setattr("video_pipeline.layers.generator.GeminiImageGenerator", lambda settings: ai)
    args = build_parser().parse_args(["layers", str(run_dir), "--scene", "3"])
    run_command(args, Settings())
    assert sorted(ai.kinds()) == ["decor", "walker"]
    assert {e.step for e in journal(run_dir)} == {"visuals"} and len(journal(run_dir)) == 2
    assert (visuals / "scene_03.png").exists() and not (visuals / "scene_00.png").exists()


# --------------------------------------------------------------------------- circuit breaker (#216)

EVERYTHING_REFUSED = {
    k: 99 for k in ("decor", "standing", "walker", "face", "face_closed", "hand_held", "hand_open", "crowd", "profile")
}


def test_the_circuit_breaker_stops_the_calls_after_four_drawings_definitely_lost(run: tuple[Path, Path]) -> None:
    run_dir, visuals = run
    settings = Settings()
    settings.visuals.max_workers = 1
    gen, ai = make(settings, bad=EVERYTHING_REFUSED)
    with costs.context(run_dir, "visuals"), pytest.raises(RuntimeError) as e:
        gen.generate(make_script(), visuals)
    assert len(ai.calls) == 8, "4 drawings refused twice: 8 paid calls, then nothing more"
    assert len(journal(run_dir)) == 8 and sum(x.usd for x in journal(run_dir)) == pytest.approx(8 * PRICE)
    message = str(e.value)
    assert "Arrêt après 4 dessins" in message and "gardez-les s'ils sont bons" in message and "scène" in message
    assert "changez le style" not in message
    assert message.count("(scène") >= 4
    index = gen.load_index(visuals)
    assert sum(1 for entry in index.layers.values() if entry.refused) == 4, "the refused ones are kept and indexed"


def test_the_breaker_lets_the_calls_already_under_way_finish_and_keeps_what_was_done(run: tuple[Path, Path]) -> None:
    run_dir, visuals = run
    settings = Settings()
    settings.visuals.max_workers = 4
    # Only the first kinds of the level are ruined: the good drawings made before the stop are kept and indexed.
    gen, ai = make(settings, bad={"decor": 99, "standing": 99, "walker": 99, "crowd": 99, "profile": 99})
    with costs.context(run_dir, "visuals"), pytest.raises(RuntimeError, match="Arrêt après 4"):
        gen.generate(make_script(), visuals)
    index = gen.load_index(visuals)
    good = [k for k, entry in index.layers.items() if not entry.refused]
    refused = len(index.layers) - len(good)
    # 4 drawings lost, plus at most the (workers - 1) others already under way, two calls each, and the good ones
    assert 4 <= refused <= 4 + settings.visuals.max_workers - 1
    assert len(ai.calls) <= 2 * refused + len(good)
    assert good and all((visuals / LAYERS_DIR / index.layers[k].file).exists() for k in good)
    assert len(journal(run_dir)) == len(ai.calls), "every paid call is recorded"


def test_a_rerun_after_the_breaker_does_not_pay_again_what_was_done_or_refused(run: tuple[Path, Path]) -> None:
    run_dir, visuals = run
    settings = Settings()
    settings.visuals.max_workers = 1
    gen, ai = make(settings, bad=EVERYTHING_REFUSED)
    with costs.context(run_dir, "visuals"), pytest.raises(RuntimeError):
        gen.generate(make_script(), visuals)
    before = len(ai.calls)
    again, ai2 = make(settings, bad=EVERYTHING_REFUSED)
    with costs.context(run_dir, "visuals"), pytest.raises(RuntimeError):
        again.generate(make_script(), visuals)
    refused = {k for k, v in again.load_index(visuals).layers.items() if v.refused}
    assert len(refused) >= 4 and len(ai2.calls) <= 8, "the four refused ones wait for the user, only new ones are tried"
    assert before == 8


@pytest.mark.slow
def test_the_report_names_the_scenes_to_take_up_again_and_the_progress_is_sent(run: tuple[Path, Path]) -> None:
    from video_pipeline import events

    _, visuals = run
    seen: list[dict[str, Any]] = []
    settings = Settings()
    settings.visuals.max_workers = 1
    gen, _ = make(settings, bad={"walker": 9})
    with events.listening(seen.append), pytest.raises(RuntimeError, match="scène 4"):
        gen.generate(make_script(), visuals)
    report = next(e for e in reversed(seen) if e["type"] == "layers_report")
    assert report["refused_scenes"] == [4] and report["drawn"] >= 10 and report["tripped"] is False
    steps = [e["detail"] for e in seen if e["type"] == "progress" and e.get("step") == "visuals"]
    assert steps and steps[-1].startswith("dessin ") and " / " in steps[-1]


# --------------------------------------------------------------------------- the sleeve of a hand (#258)


def _sleeve(opened: bool = False, *, left: int = 0, right: int = 0, bottom: bool = False) -> Any:
    """A hand whose sleeve also runs off a side: ``left``/``right`` rows of contact (of 960), or off the bottom."""
    img = d.hand(not opened)
    if right:
        d.cv2.rectangle(img, (270, 0), (d.W - 1, right), d.CLOTH, -1)
    if left:
        d.cv2.rectangle(img, (0, 0), (270, left), d.CLOTH, -1)
    if bottom:
        d.cv2.rectangle(img, (240, 330), (300, d.H - 1), d.CLOTH, -1)  # an arm hanging down off the picture
    return img


@pytest.mark.parametrize("kind", ["hand_held", "hand_open"])
def test_a_sleeve_running_off_the_top_and_a_side_is_accepted_up_to_the_limit(kind: str) -> None:
    opened = kind == "hand_open"
    assert refusal_codes(kind, _sleeve(opened, right=220)) == [], "the sleeve leaves by the right (23 % of the side)"
    assert refusal_codes(kind, _sleeve(opened, left=210)) == [], "the sleeve leaves by the left (21 % of the side)"
    assert refusal_codes(kind, _sleeve(opened, left=200, right=200)) == [], "both sides at once"
    limit = int(checks.MAX_SIDE_CONTACT * d.H)
    assert refusal_codes(kind, _sleeve(opened, right=limit - 8)) == []
    over = checks.check_layer(kind, _sleeve(opened, right=limit + 30))
    assert [r.code for r in over] == ["bord"] and "droite" in over[0].french and "gauche" not in over[0].french


@pytest.mark.parametrize("kind", ["hand_held", "hand_open"])
def test_a_hand_cut_by_the_bottom_is_still_refused(kind: str) -> None:
    refused = checks.check_layer(kind, _sleeve(kind == "hand_open", bottom=True))
    assert [r.code for r in refused] == ["bord"] and "bas" in refused[0].french
    both = checks.check_layer(kind, _sleeve(kind == "hand_open", right=220, bottom=True))
    assert "bas" in both[0].french and "droite" not in both[0].french, "the side is fine, only the bottom is named"


def test_the_other_kinds_are_as_strict_as_before_about_the_sides() -> None:
    standing = d.standing()
    standing[:, :60] = d.CLOTH
    assert any(r.code == "bord" and "gauche" in r.french for r in checks.check_layer("standing", standing))
    walker = d.walker()
    walker[300:700, -40:] = d.CLOTH
    assert "bord" in refusal_codes("walker", walker)
    face = d.face()
    face[:, :40] = d.CLOTH
    assert "bord" in refusal_codes("face", face)
    assert checks.EDGES["standing"] == frozenset({"bas"}) and checks.EDGES["face"] == frozenset({"bas"})
    assert checks.EDGES["crowd"] == frozenset({"bas", "gauche", "droite"})


def test_the_second_try_of_a_hand_does_not_contradict_the_sleeve_coming_from_the_top() -> None:
    hand = next(r for r in checks.check_layer("hand_held", _sleeve(bottom=True)) if r.code == "bord").english
    assert "only the sleeve may run off the top or a side edge" in hand and "on every side" not in hand
    standing = d.standing()
    standing[:, :60] = d.CLOTH
    other = next(r for r in checks.check_layer("standing", standing) if r.code == "bord").english
    assert other == "Keep the whole drawing inside the picture, with a margin of green on every side."


def test_what_enters_the_cache_key_of_a_hand_did_not_change() -> None:
    """The prompt is in the key: changing its text would make the accepted hands be redrawn, and paid again."""
    import hashlib

    gen, _ = make()
    specs, _, _ = gen.specs(make_script())
    digests = {s.kind: hashlib.sha256(s.prompt.encode()).hexdigest()[:16] for s in specs if s.kind.startswith("hand")}
    assert digests == {"hand_held": "e83232f1d8e560d2", "hand_open": "5c79b7cf6f648dd2"}
    assert "coming from the top of the picture" in next(s.prompt for s in specs if s.kind == "hand_held")


def test_the_measures_of_a_refused_sleeve_say_how_long_it_touches_each_side() -> None:
    inspected = checks.inspect_layer("hand_held", _sleeve(right=500))
    assert inspected.measures["contact_droite"] == pytest.approx(500 / d.H, abs=0.01)
    assert inspected.measures["contact_gauche"] == 0.0


def test_a_decor_object_drawn_high_on_a_wall_is_refused() -> None:
    """Louis, 16 Dec 2026: Gemini drew « the crank on the gear mechanism » as a picture on the wall; the hand would
    have let the object fly up there."""
    high = checks.inspect_pair("decor_object", d.decor(), d.decor_with((230, 120, 330, 180)))
    assert [r.code for r in high.refusals] == ["haut"] and high.measures["centre_zone_y"] < 0.4
    low = checks.inspect_pair("decor_object", d.decor(), d.decor_with())
    assert low.refusals == [] and low.measures["centre_zone_y"] > 0.7
