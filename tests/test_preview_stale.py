"""A preview is hidden when its scene changed, and only then (#288, #378). No FFmpeg: the previews are empty files."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from video_pipeline.core import run_state as rs
from video_pipeline.core.config import Settings
from video_pipeline.core.drawings import LayerEntry, LayersIndex, SceneLayers
from video_pipeline.core.segments import SegmentEntry, SegmentsIndex
from video_pipeline.engines.montage.assembler import Assembler
from video_pipeline.engines.montage.inputs import load_inputs, video_chain
from video_pipeline.engines.montage.preview_state import PREVIEWS, PreviewState
from video_pipeline.engines.montage.scene_render import segment_key


def _file(path: Path, age: int, content: str = "x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    os.utime(path, (age, age))
    return path


def _edit(path: Path, change: Callable[[dict[str, Any]], None]) -> None:
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    change(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def _run(run: Path) -> Path:
    """Three 2D scenes with a still image, drawings and a recorded preview each."""
    scenes, timings = [], []
    index = LayersIndex()
    for i in range(3):
        staging = {"subject": "scenery", "action": "none", "framing": "wide", "decor": "a harbour"}
        shot = {"frame": "a quay", "motion": "he waits", "camera": "static", "light": "day", "characters": ["a"]}
        scenes.append({"text": "un deux", "beat": "hook", "claims": [], "shot": shot, "staging": staging})
        words = [{"text": "un", "start": i * 2.0, "end": i * 2.0 + 1}]
        timings.append(
            {"index": i, "text": "un deux", "start": i * 2.0, "duration": 2.0, "words": words, "audio_path": "v.mp3"}
        )
        _file(run / rs.VISUALS_DIR / f"scene_{i:02d}.png", 100, f"picture {i}")
        _file(run / rs.VISUALS_DIR / "layers" / f"decor_{i}.png", 100, f"drawing {i}")
        _file(run / rs.VISUALS_DIR / "layers" / f"decor_{i}.marks.json", 100, "{}")
        index.layers[f"decor_{i}"] = LayerEntry(key="k", kind="decor", file=f"decor_{i}.png")
        index.scenes[str(i)] = SceneLayers(recipe="living_set", layers=[f"decor_{i}"])
    cast = [{"id": "a", "name": "Ada", "real_person": False, "look": "a red scarf"}]
    script = {"title": "t", "description": "d", "hashtags": [], "hook": "un", "setting": "s", "palette": "warm"}
    _file(run / rs.SCRIPT, 100, json.dumps({**script, "cast": cast, "scenes": scenes}))
    _file(run / rs.TIMELINE, 100, json.dumps({"voice_engine": "edge", "scenes": timings}))
    _file(run / rs.VOICE, 100, "voice")
    _file(run / rs.VISUALS_DIR / "layers" / "index.json", 100, index.model_dump_json())
    previews = PreviewState(Settings(), run)
    for i in range(3):
        _file(run / "segments" / f"preview_{i:02d}.mp4", 1000)
        previews.record(i)
        assert previews.fingerprint(i)
    return run


def _stale(run: Path, settings: Settings | None = None) -> list[int]:
    previews = PreviewState(settings or Settings(), run)
    return [i for i in range(3) if previews.stale(i)]


def _choice(**values: str) -> Callable[[Path], None]:
    return lambda run: _edit(
        run / rs.VISUALS_DIR / "layers" / "choices.json", lambda d: d.update({"scenes": {"1": values}})
    )


def _script(change: Callable[[dict[str, Any]], None]) -> Callable[[Path], None]:
    return lambda run: _edit(run / rs.SCRIPT, lambda d: change(d["scenes"][1]))


def _montage(**values: Any) -> Callable[[Path], None]:
    return lambda run: _edit(run / rs.ASSEMBLY, lambda d: d.update(values))


def _sound(run: Path) -> None:
    _file(run / "ambiance" / "a.mp3", 100, "waves")
    _edit(
        run / rs.AMBIENCE,
        lambda d: d.update({"scenes": {"1": {"fichier": "ambiance/a.mp3", "secondes": 2.0, "actif": True}}}),
    )


#: What can change on scene 2 alone.
SCENE_CHANGES: dict[str, Callable[[Path], None]] = {
    "plan": _choice(recipe="character_walks"),
    "mode": _choice(mode="still"),
    "drawing": lambda run: _file(run / rs.VISUALS_DIR / "layers" / "decor_1.png", 100, "another drawing") and None,
    "marker": lambda run: _file(run / rs.VISUALS_DIR / "layers" / "decor_1.marks.json", 100, '{"a": 1}') and None,
    "staging by hand": _script(lambda s: s["staging"].update(decor="a market")),
    "flash": _montage(flash_scenes=[1]),
    "camera": _montage(camera_moves={"1": "left"}),
    "sound": _sound,
}


@pytest.mark.parametrize("name", SCENE_CHANGES)
def test_a_change_on_one_scene_makes_only_its_preview_stale(tmp_path: Path, name: str) -> None:
    run = _run(tmp_path)
    assert _stale(run) == []
    SCENE_CHANGES[name](run)
    assert _stale(run) == [1], name


def test_a_slide_makes_a_scene_depend_on_the_one_before(tmp_path: Path) -> None:
    run = _run(tmp_path)
    _montage(transition_scenes=[2])(run)
    assert _stale(run) == [2]
    PreviewState(Settings(), run).record(2)
    _file(run / rs.VISUALS_DIR / "scene_01.png", 100, "redrawn picture")
    assert _stale(run) == [1, 2]


def test_the_music_and_the_selection_of_other_scenes_change_nothing(tmp_path: Path) -> None:
    run = _run(tmp_path)
    _montage(music="song.mp3", music_start=4.0)(run)
    _edit(run / rs.CLIPS_DIR / "index.json", lambda d: d.update(selected=[0]))
    assert _stale(run) == []


def test_a_new_voice_or_a_new_setting_makes_every_preview_stale(tmp_path: Path) -> None:
    run = _run(tmp_path)
    louder = Settings()
    louder.assembler.voice_volume = 0.5
    assert _stale(run, louder) == [0, 1, 2]
    _file(run / rs.VOICE, 100, "another voice")
    assert _stale(run) == [0, 1, 2]


def test_going_back_to_the_previous_choice_makes_the_preview_valid_again(tmp_path: Path) -> None:
    run = _run(tmp_path)
    _choice(mode="still")(run)
    assert _stale(run) == [1]
    _choice()(run)
    assert _stale(run) == []


def test_a_preview_without_fingerprint_follows_the_file_dates_until_rendered_again(tmp_path: Path) -> None:
    run = _run(tmp_path)
    for text in ("not json", '{"scenes": 3}', None):
        if text is None:
            (run / "segments" / PREVIEWS).unlink()
        else:
            (run / "segments" / PREVIEWS).write_text(text, encoding="utf-8")
        assert _stale(run) == [], text
    os.utime(run / rs.VISUALS_DIR / "scene_01.png", (2000, 2000))
    assert _stale(run) == [1]


def test_no_preview_is_never_stale_and_a_broken_run_raises_nothing(tmp_path: Path) -> None:
    assert not PreviewState(Settings(), tmp_path).stale(0)
    run = _run(tmp_path)
    (run / rs.TIMELINE).write_text("{", encoding="utf-8")
    assert _stale(run) == [0, 1, 2]


def test_whatever_changes_the_segment_key_changes_the_fingerprint(tmp_path: Path) -> None:
    """Guard: the key of a segment (still or 2D) must never know a fact the fingerprint ignores."""
    pytest.importorskip("cv2")
    from video_pipeline.engines.motion2d.render import scene_setup, segment_key_2d

    def keys(run: Path, settings: Settings) -> tuple[str, str]:
        inputs = load_inputs(settings, run)
        chain, _ = video_chain(Assembler(settings), inputs, 1)
        source = inputs.visuals[1]
        assert source is not None
        flash = Assembler(settings)._flash(inputs.effects.scenes[1])
        with pytest.MonkeyPatch.context() as patch:  # the drawings of this test are not real pictures
            patch.setattr("video_pipeline.engines.motion2d.render.load_bgr", lambda path: path)
            patch.setattr("video_pipeline.engines.motion2d.render.load_marks", lambda folder, entry: None)
            two_d = segment_key_2d(scene_setup(settings, run, 1, inputs), flash) if not _taken(run) else "-"
        return segment_key(settings, source, chain, inputs.frames[1], True), two_d

    def _taken(run: Path) -> bool:
        path = run / rs.VISUALS_DIR / "layers" / "choices.json"
        return path.exists() and '"still"' in path.read_text(encoding="utf-8")

    changes = {
        **SCENE_CHANGES,
        "ambience": _script(lambda s: s["staging"].update(ambience="dust")),
    }
    changed = []
    for name, change in changes.items():
        run = _run(tmp_path / name)
        before = keys(run, Settings()), PreviewState(Settings(), run).fingerprint(1)
        change(run)
        after = keys(run, Settings()), PreviewState(Settings(), run).fingerprint(1)
        if before[0] != after[0]:
            changed.append(name)
            assert before[1] != after[1], name
    assert {"mode", "drawing", "flash", "ambience"} <= set(changed)


def test_the_page_tells_the_stale_previews_without_loading_numpy_or_opencv(tmp_path: Path) -> None:
    run = _run(tmp_path)
    code = (
        "import sys; from pathlib import Path; from video_pipeline.core.config import Settings;"
        "from video_pipeline.engines.montage.preview_state import PreviewState;"
        "p = PreviewState(Settings(), Path(sys.argv[1]));"
        "assert [p.stale(i) for i in range(3)] == [False] * 3;"
        "assert p.fingerprint(1);"
        "assert not {'cv2', 'numpy'} & set(sys.modules)"
    )
    subprocess.run([sys.executable, "-c", code, str(run)], check=True)


def test_what_a_render_said_is_shown_only_while_the_scene_is_the_one_rendered(tmp_path: Path) -> None:
    run = _run(tmp_path)
    previews = PreviewState(Settings(), run)
    entry = SegmentEntry(key="k", frames=60, fps=30, file="scene_01.mp4", sha256="h")
    entry.notes, entry.seen = ["Rien à animer."], previews.fingerprint(1)
    SegmentsIndex(scenes={"1": entry}).save(run / "segments")
    assert PreviewState(Settings(), run).notes(1) == ["Rien à animer."]
    _script(lambda s: s["staging"].update(ambience="snow"))(run)
    assert PreviewState(Settings(), run).notes(1) == []


def test_the_local_server_loads_without_numpy_or_opencv() -> None:
    code = "import sys, video_pipeline.app.server; assert not {'cv2', 'numpy'} & set(sys.modules)"
    subprocess.run([sys.executable, "-c", code], check=True)
