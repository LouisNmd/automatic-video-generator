"""History of the replaced images (#238): nothing generated is lost, going back is free."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from video_pipeline.core.config import Settings
from video_pipeline.engines.images.visuals import KeyframeGenerator, history
from video_pipeline.engines.images.visuals.models import MANUAL
from video_pipeline.workflow import editing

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


# ---------------------------------------------------------------------------------------- clearing (#256)


def _history_with_two_scenes(
    tmp_path: Path, gen: tuple[KeyframeGenerator, FakeAI]
) -> tuple[Path, KeyframeGenerator, FakeAI]:
    generator, ai = gen
    script: dict[str, Any] = _example()
    out = tmp_path / "run" / "visuals"
    generator.generate(script, out)
    generator.generate(script, out, force={3})
    generator.generate(script, out, force={3})
    generator.generate(script, out, force={4})
    return out, generator, ai


def test_clearing_deletes_the_old_versions_and_nothing_else(
    tmp_path: Path, gen: tuple[KeyframeGenerator, FakeAI]
) -> None:
    out, generator, ai = _history_with_two_scenes(tmp_path, gen)
    current = {p.name: p.read_bytes() for p in out.glob("scene_*.png")}
    index_before = (out / "index.json").read_bytes()
    found = history.usage(out)
    assert found.versions == 3 and found.bytes > 0 and {p.name for p in found.places} == {"3", "4"}
    assert {p.kind for p in found.places} == {"scene"}

    done = history.clear(out)
    assert (done.files, done.bytes) == (3, found.bytes)
    assert list((out / history.REPLACED_DIR).iterdir()) == []
    assert history.load(out).images == {}
    assert history.usage(out) == history.Usage()
    assert {p.name: p.read_bytes() for p in out.glob("scene_*.png")} == current
    assert (out / "index.json").read_bytes() == index_before

    calls = len(ai.calls)
    generator.generate(_example(), out)  # a resume costs nothing and redraws nothing
    assert len(ai.calls) == calls


def test_clearing_one_image_leaves_the_others_and_a_run_without_history_is_fine(
    tmp_path: Path, gen: tuple[KeyframeGenerator, FakeAI]
) -> None:
    out, _, _ = _history_with_two_scenes(tmp_path, gen)
    done = history.clear(out, ["scene_03"])
    assert done.files == 2
    assert [v.file for v in history.versions(out, out / "scene_04")] != []
    assert history.versions(out, out / "scene_03") == []
    assert history.usage(out, ["scene_04"]).versions == 1

    empty = tmp_path / "other" / "visuals"
    empty.mkdir(parents=True)
    assert history.clear(empty) == history.Cleared()
    assert not (empty / history.HISTORY).exists(), "nothing is written for a run without history"


def test_files_with_no_entry_are_counted_apart_and_never_deleted(
    tmp_path: Path, gen: tuple[KeyframeGenerator, FakeAI]
) -> None:
    out, _, _ = _history_with_two_scenes(tmp_path, gen)
    stray = out / history.REPLACED_DIR / "scene_09.png"  # set aside before #238: no entry
    stray.write_bytes(b"old")
    assert history.usage(out).unlisted_files == 1 and history.usage(out).unlisted_bytes == 3
    done = history.clear(out)
    assert (done.unlisted_files, done.unlisted_bytes) == (1, 3)
    assert stray.read_bytes() == b"old"


def test_an_entry_pointing_outside_the_spare_folder_is_kept_and_its_file_untouched(
    tmp_path: Path, gen: tuple[KeyframeGenerator, FakeAI]
) -> None:
    out, _, _ = _history_with_two_scenes(tmp_path, gen)
    precious = out / "scene_03.png"
    data = history.load(out)
    data.images["scene_03"][0].file = "scene_03.png"  # a damaged history must never cost a current image
    (out / history.HISTORY).write_text(data.model_dump_json(), encoding="utf-8")
    history.clear(out)
    assert precious.is_file()
