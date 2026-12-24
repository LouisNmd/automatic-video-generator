"""A drawing is shown by a French name, never by its identifier (#390)."""

import pytest

from video_pipeline.engines.images.layers.models import layer_name


@pytest.mark.parametrize(
    ("layer_id", "kind", "scenes", "name"),
    [
        ("scene:1", "scene", [1], "Scène 2"),
        ("lit:0", "lit_character", [0], "Scène 1"),
        ("decor:2", "decor", [2], "Décor, scène 3"),
        ("object:3", "lit_object", [3], "Objet, scène 4"),
        ("decor:study", "decor", [0, 2], "Décor, scène 1, 3"),
        ("character:roi", "character", [0], "Le roi"),
        ("scene:4", "scene", [], "Scène 5"),
    ],
)
def test_the_name_of_a_drawing(layer_id: str, kind: str, scenes: list[int], name: str) -> None:
    assert layer_name(layer_id, kind, scenes, {"roi": "Le roi"}) == name
