"""At night the drawings show the source of their light (#470), and nothing already drawn is paid again."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from tests.test_shot_review import script_data, sha256_file
from video_pipeline.core.config import Settings
from video_pipeline.core.light_words import light_source, night_wanting_light
from video_pipeline.core.script_models import Script
from video_pipeline.engines.images.layers import prompts
from video_pipeline.engines.images.layers.generator import LayerEntry, LayerGenerator, LayersIndex


@pytest.mark.parametrize(
    ("text", "source"),
    [
        ("a dark oak desk lit by a candle", "candle"),
        ("a narrow street at night, a street lamp", "street lamp"),
        ("a stone hut, an oil lamp on the table", "oil lamp"),
        ("a sunny morning, a lamp on the desk", None),
        ("a cellar in total darkness, an unlit candle", None),
        ("she hides behind the fireplace", None),
        ("a lamplighter, fireflies and moonlight", None),
        ("a room with no candle", None),
    ],
)
def test_the_source_named_by_a_description(text: str, source: str | None) -> None:
    assert light_source(text) == source


def test_a_night_with_no_source_wants_one_unless_the_dark_is_asked() -> None:
    assert night_wanting_light("a bare ledge at night")
    assert not night_wanting_light("a bare ledge at night, pitch black")
    assert not night_wanting_light("a bare ledge at noon")
    assert not night_wanting_light("a laboratory with shelves")


def _sent(decor: str, recipe: str = "lit_character", before: int = 0) -> str:
    script = Script.model_validate(script_data())
    scene = script.scenes[0]
    scene = scene.model_copy(update={"shot": scene.shot.model_copy(update={"light": "soft", "frame": "she waits"})})
    assert scene.staging is not None
    staging = scene.staging.model_copy(update={"decor": decor, "object": "a letter"})
    build = prompts.lit_character if recipe == "lit_character" else prompts.lit_object
    return build("cartoon", script, scene, staging, "left", before=before)


@pytest.mark.parametrize("recipe", ["lit_character", "lit_object"])
def test_what_is_sent(recipe: str) -> None:
    night = _sent("a study at night, a lit lantern", recipe)
    assert "Lit by the lantern visible in the picture, on the left side" in night
    assert "outside the picture" not in night
    assert "one that fits the era" in _sent("a mountain ledge at night", recipe)
    for unchanged in ("a garden on a sunny morning", "a cellar in darkness", "a laboratory"):
        assert _sent(unchanged, recipe) == _sent(unchanged, recipe, before=470)


@pytest.mark.parametrize("before", [470, 434])
def test_a_night_drawing_made_before_is_not_paid_again(tmp_path: Path, before: int) -> None:
    data = script_data()
    for scene in data["scenes"]:
        scene["shot"]["light"] = "a candle"
        scene["shot"]["frame"] = "a beam of light on her face"
    generator = LayerGenerator(Settings())
    visuals = tmp_path / "visuals"
    (visuals / "cast").mkdir(parents=True)
    (visuals / "cast" / "sage.png").write_bytes(b"sage")
    specs, _, _ = generator.specs(data, None, visuals)
    index = LayersIndex()
    layers = visuals / "layers"
    layers.mkdir()
    changed = 0
    for spec in specs:
        (layers / spec.file).write_bytes(b"drawn")
        old = spec.former[0 if before == 470 else -1] if spec.former else spec.prompt
        key = generator._key(spec, visuals, layers, index, old)
        assert key is not None
        changed += key != generator._key(spec, visuals, layers, index)
        index.layers[spec.id] = LayerEntry(
            key=key, kind=spec.kind, file=spec.file, sha256=sha256_file(layers / spec.file)
        )
    assert changed
    (layers / "index.json").write_text(index.model_dump_json(), encoding="utf-8")
    plan = generator.plan(data, visuals)
    assert plan.new == []  # nothing to draw: $0


def test_the_rule_is_in_the_prompts_that_write_shots() -> None:
    root = Path(__file__).parents[1] / "prompts"
    for name in ("image_rules.txt", "first_image_system.txt"):
        assert "source de la lumière dans l'image" in (root / name).read_text(encoding="utf-8")


def test_the_drawings_do_not_load_opencv() -> None:
    code = "import sys, video_pipeline.engines.images.layers.specs; assert 'cv2' not in sys.modules"
    subprocess.run([sys.executable, "-c", code], check=True)
