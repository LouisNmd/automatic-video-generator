"""History of the replaced images (#238): nothing generated is lost, going back is free."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from video_pipeline.app import editing
from video_pipeline.config import Settings
from video_pipeline.visuals import KeyframeGenerator, history
from video_pipeline.visuals.models import MANUAL

from .test_visuals import FakeAI, _example, _scenes_with


@pytest.fixture
def gen() -> tuple[KeyframeGenerator, FakeAI]:
    settings = Settings()
    ai = FakeAI(settings)
    return KeyframeGenerator(settings, ai=ai), ai


def test_redrawing_twice_keeps_three_versions_and_going_back_costs_nothing(
    tmp_path: Path, gen: tuple[KeyframeGenerator, FakeAI]
) -> None:
    generator, ai = gen
    script: dict[str, Any] = _example()
    out = tmp_path / "visuals"
    generator.generate(script, out)
    first = (out / "scene_03.png").read_bytes()

    generator.generate(script, out, force={3})
    second = (out / "scene_03.png").read_bytes()
    generator.generate(script, out, force={3})
    third = (out / "scene_03.png").read_bytes()
    assert len({first, second, third}) == 3

    found = history.versions(out, out / "scene_03")
    assert len(found) == 2  # the two older ones; the current one is the third
    assert {(out / v.file).read_bytes() for v in found} == {first, second}
    assert all(v.kind == "generated" and v.prompt and v.key and v.date for v in found)
    assert all((out / v.file).parent.name == "_remplacées" for v in found)

    # Back to the first one, free: the current one joins the history.
    oldest = next(v for v in found if (out / v.file).read_bytes() == first)
    index = generator.load_index(out)
    index.scenes["3"] = history.restore(out, out / "scene_03", oldest.id, index.scenes["3"])
    generator.save_index(out, index)
    assert (out / "scene_03.png").read_bytes() == first
    assert {(out / v.file).read_bytes() for v in history.versions(out, out / "scene_03")} == {second, third}

    calls = len(ai.calls)
    generator.generate(script, out)  # resume: the restored image is a choice, not redrawn
    assert len(ai.calls) == calls
    assert (out / "scene_03.png").read_bytes() == first
    assert generator.load_index(out).scenes["3"].kind == MANUAL


def test_a_failed_generation_changes_nothing(tmp_path: Path, gen: tuple[KeyframeGenerator, FakeAI]) -> None:
    generator, ai = gen
    script = _example()
    out = tmp_path / "visuals"
    generator.generate(script, out)
    before = (out / "scene_02.png").read_bytes()
    ai.fail = {"scene_02"}
    with pytest.raises(RuntimeError):
        generator.generate(script, out, force={2})
    assert (out / "scene_02.png").read_bytes() == before
    assert history.versions(out, out / "scene_02") == []
    assert not (out / history.HISTORY).exists()


def test_a_character_and_a_hand_dropped_image_are_kept(tmp_path: Path, gen: tuple[KeyframeGenerator, FakeAI]) -> None:
    generator, _ = gen
    script = _example()
    out = tmp_path / "visuals"
    generator.generate(script, out)
    wallis = (out / "cast" / "wallis.png").read_bytes()

    # The app drops its own image over a generated one, then removes it to redraw: both files are kept.
    editing.drop_image(out / "cast" / "wallis", b"\x89PNG\r\n\x1a\n" + b"mine", out)
    generated = history.versions(out, out / "cast" / "wallis")
    assert [(out / v.file).read_bytes() for v in generated] == [wallis]
    assert editing.delete_image(out / "cast" / "wallis", out)
    kept = history.versions(out, out / "cast" / "wallis")
    assert [v.kind for v in kept] == ["manuel", "generated"] or [v.kind for v in kept] == ["generated", "manuel"]
    assert not (out / "cast" / "wallis.png").exists()
    assert any((out / v.file).read_bytes().endswith(b"mine") for v in kept if v.kind == "manuel")


def test_a_run_without_history_loads_and_an_unreadable_one_is_ignored(tmp_path: Path) -> None:
    out = tmp_path / "visuals"
    out.mkdir()
    assert history.load(out).images == {}
    assert history.versions(out, out / "scene_00") == []
    (out / history.HISTORY).write_text("{not json", encoding="utf-8")
    assert history.load(out).images == {}


def test_restoring_a_missing_version_is_refused_in_french(tmp_path: Path) -> None:
    out = tmp_path / "visuals"
    out.mkdir()
    with pytest.raises(ValueError, match="n'existe plus"):
        history.restore(out, out / "scene_00", "v9", None)


def test_versions_whose_file_was_removed_are_not_listed(tmp_path: Path, gen: tuple[KeyframeGenerator, FakeAI]) -> None:
    generator, _ = gen
    script = _example()
    out = tmp_path / "visuals"
    generator.generate(script, out)
    generator.generate(script, out, force={1})
    (found,) = history.versions(out, out / "scene_01")
    (out / found.file).unlink()
    assert history.versions(out, out / "scene_01") == []
    assert json.loads((out / history.HISTORY).read_text(encoding="utf-8"))["images"]["scene_01"]


def test_shots_of_a_restored_character_are_named(tmp_path: Path) -> None:
    script = _example()
    assert _scenes_with(script, "edward")  # the route names these scenes (0-based) as redrawn_scenes
