"""What a finished video is recognised by must not move while the code is reorganised (#445).

``tests/fixtures/run_temoin/`` is a small run made once with fake providers (flat pictures, a tone, a fake clip). It is
committed as it is: the values below are computed from its files and compared with ``run_temoin_attendu.json``. A
changed value means an existing video would be « to redo », and may be paid again.

To write the expected values again (**forbidden in the pull requests of the « structure du code » series**; after it,
only when a ticket means to change a key)::

    REGENERATE_FROZEN=1 pytest tests/test_frozen_run.py
"""

from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path
from typing import Any

import pytest

from video_pipeline.app import run_detail, store
from video_pipeline.core import ambience_index, beam_place, scene2d_choices, segments, task_log, timeline
from video_pipeline.core import run_state as rs
from video_pipeline.core.assembly_options import AssemblyOptions
from video_pipeline.core.config import Settings
from video_pipeline.core.files import write_json_atomic
from video_pipeline.core.run_files import load_script
from video_pipeline.engines.clips.generator import ClipGenerator
from video_pipeline.engines.factcheck import fact_checker
from video_pipeline.engines.hook import filters, models
from video_pipeline.engines.images import image_texts, shot_review
from video_pipeline.engines.images.layers.generator import LayerGenerator
from video_pipeline.engines.images.visuals import KeyframeGenerator, history
from video_pipeline.engines.montage import inputs as montage_inputs
from video_pipeline.engines.montage import preview_state, scene_render
from video_pipeline.engines.motion2d import render as render2d
from video_pipeline.engines.motion2d import scene2d_effects
from video_pipeline.engines.publishing import cover
from video_pipeline.engines.script import proofreader, script_review
from video_pipeline.engines.sound import ambience
from video_pipeline.engines.themes import theme_suggester
from video_pipeline.engines.titles import title_engine
from video_pipeline.engines.voice.voice_generator import VoiceGenerator
from video_pipeline.workflow import fingerprints, planning, scene_validation, validation

from .conftest import requires_ffmpeg

HERE = Path(__file__).parent
FIXTURE = HERE / "fixtures" / "run_temoin"
EXPECTED = HERE / "fixtures" / "run_temoin_attendu.json"
RUN = "20261201_100000_temoin"
#: Date given to every file of the copy: a few keys and versions read it.
MTIME = 1_764_580_000


def temoin_settings(output: Path) -> Settings:
    """The settings the witness run was made with."""
    settings = Settings()
    settings.output_dir = output
    settings.use_elevenlabs = True
    settings.elevenlabs_api_key = "k"
    settings.elevenlabs_voice_id = "voix-temoin"
    settings.gemini_api_key = "k"
    settings.anthropic_api_key = "k"
    settings.wavespeed_api_key = "k"
    settings.assembler.fps = 10
    settings.assembler.resolution = "216x384"
    # A fixed path: a fingerprint reads it, and the temporary folder changes at each run.
    settings.assembler.music_path = "/nonexistent/pas-de-musique.mp3"
    return settings


@pytest.fixture
def witness(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Settings, Path]:
    monkeypatch.setenv("VIDEO_GEN_DATA", str(tmp_path / "data"))
    # The depth models are downloaded on the user's machine only: a developer who has them must get the same keys.
    monkeypatch.setattr(cover, "models_available", lambda: False)
    run_dir = tmp_path / "output" / RUN
    shutil.copytree(FIXTURE / RUN, run_dir)
    _date(run_dir)
    return temoin_settings(tmp_path / "output"), run_dir


def _date(folder: Path) -> None:
    for path in sorted(folder.rglob("*"), reverse=True):
        os.utime(path, (MTIME, MTIME))
    os.utime(folder, (MTIME, MTIME))


def _plain(value: Any) -> Any:
    """Models and dataclasses as JSON data."""
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, set):
        return sorted(_plain(v) for v in value)
    return value


def _stages(settings: Settings, run_dir: Path) -> dict[str, Any]:
    return {
        "fingerprints": {stage: fingerprints.fingerprint(run_dir, settings, stage) for stage in rs.STAGES},
        "edit_fingerprint": fingerprints.edit_fingerprint(run_dir, settings),
        "stage_states": _plain(validation.stage_states(run_dir, settings)),
        "scene_states": _plain(scene_validation.scene_states(run_dir, settings)),
        "plan_resume": _plain(planning.plan_run(run_dir, settings, "resume")),
        "plan_assemble": _plain(planning.plan_run(run_dir, settings, "assemble")),
    }


def _keys(settings: Settings, run_dir: Path) -> dict[str, Any]:
    visuals = run_dir / rs.VISUALS_DIR
    raw = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))
    script = load_script(raw)
    texts = [scene["text"] for scene in raw["scenes"]]
    voice = VoiceGenerator(settings)
    clips = ClipGenerator(settings)
    model = clips.model_for(ClipGenerator.load_index(run_dir / rs.CLIPS_DIR), 6, _default_model(settings))
    frame = visuals / "scene_06.png"
    inputs = montage_inputs.load_inputs(settings, run_dir)
    previews = preview_state.PreviewState(settings, run_dir)
    choices = cover.read_choices(run_dir)
    layers = LayerGenerator(settings)
    index = LayerGenerator.load_index(visuals)
    specs, _, _ = layers.specs(raw, visuals_dir=visuals)
    return {
        "voice_take": voice._take_key(voice.take_text(texts)),
        "voice_scene": [voice._cache_key(text) for text in texts],
        "keyframe_model": KeyframeGenerator(settings)._model_key(),
        "keyframes_to_draw": _plain(KeyframeGenerator(settings).plan(raw, visuals)),
        "drawings": {spec.id: layers._key(spec, visuals, visuals / "layers", index) for spec in specs},
        "clip": clips._key("a prompt", frame, model, clips.client_for(model)),
        "clip_base": clips._base("a prompt", frame),
        "segment_still": scene_render.segment_key(settings, visuals / "scene_00.png", "zoompan", 16),
        "segment_clip": scene_render.segment_key(settings, run_dir / "clips" / "scene_06.mp4", "scale", 16),
        "segment_2d": {
            str(i): render2d.segment_key_2d(render2d.scene_setup(settings, run_dir, i, inputs))
            for i in render2d.two_d_scenes(run_dir, len(script.scenes), {6})
        },
        "preview": [previews.fingerprint(i) for i in range(len(script.scenes))],
        "ambience": ambience._key("wind in the trees", 2.1, settings.voice.sfx_model),
        "cover_background": cover.background_key(run_dir, raw, choices),
        "cover": cover.fingerprint(run_dir, raw, choices),
        "drawing_signature": [scene2d_effects.drawing_signature(visuals, i) for i in range(len(script.scenes))],
    }


def _default_model(settings: Settings) -> Any:
    from video_pipeline.core.clip_models import get_model

    return get_model(settings, None)


def _hashes(run_dir: Path) -> dict[str, Any]:
    raw = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))
    script = load_script(raw)
    return {
        "script_review": script_review.texts_hash(raw),
        "proofreader": proofreader.texts_hash(raw),
        "hook_engine": filters.text_digest({"é": raw["title"], "a": [1, 2]}),
        "title_engine": title_engine.text_hash(script),
        "shot_review": [shot_review.plan_fingerprint(script, i) for i in range(len(script.scenes))],
        "image_texts": image_texts.text_hash("Un été à l'hôtel"),
        "fact_checker_script": fact_checker.script_hash(raw),
        "fact_checker_scenes": [fact_checker.scene_hash(scene) for scene in raw["scenes"]],
    }


def _detail(settings: Settings, run_dir: Path) -> Any:
    """The run page. Dates, versions of files and the temporary folder change from a machine to another."""
    text = run_detail.build_detail(run_dir, settings).model_dump_json()
    text = text.replace(str(run_dir.parent.parent), "<tmp>")
    text = re.sub(r"\?v=[0-9a-f-]+", "?v=<v>", text)
    data = json.loads(text)

    def neutral(value: Any) -> Any:
        if isinstance(value, dict):
            return {k: "<v>" if k in ("version", "mtime", "modified") else neutral(v) for k, v in value.items()}
        return [neutral(v) for v in value] if isinstance(value, list) else value

    return neutral(data)


def _saved_files(run_dir: Path, folder: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """Every saving function on fixed content: the exact bytes each writes (they do not all use the same format)."""
    shutil.copytree(run_dir, folder)
    visuals = folder / rs.VISUALS_DIR
    support = folder / "support"
    support.mkdir()
    monkeypatch.setenv("VIDEO_GEN_APP_SUPPORT", str(support))
    before = {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}

    rs.RunState.load(folder).save(folder)
    timeline.Timeline.load(folder / rs.TIMELINE).save(folder / rs.TIMELINE)
    fact_checker.FactCheckReport.load(folder / rs.FACTCHECK).save(folder / rs.FACTCHECK)
    ambience_index.Index.load(folder).save(folder)
    AssemblyOptions.load(folder).save(folder)
    scene2d_choices.save_choices(visuals, scene2d_choices.load_choices(visuals))
    ClipGenerator.save_index(folder / rs.CLIPS_DIR, ClipGenerator.load_index(folder / rs.CLIPS_DIR))
    KeyframeGenerator.save_index(visuals, KeyframeGenerator.load_index(visuals))
    LayerGenerator.save_index(visuals, LayerGenerator.load_index(visuals))
    cover.save_choices(folder, cover.read_choices(folder))
    shot_review.ShotReview(scenes=[shot_review.SceneReview(index=0, idea="Idée")]).save(folder)
    script_review.ReviewRecord(
        review=script_review.Review(summary="Résumé", issues=[], clear=True), texts_hash="h"
    ).save(folder / rs.REVIEW)
    title_engine.TitlesFile(chosen=title_engine.Chosen(title="Titré")).save(folder)
    image_texts.keep_french(folder, {"a house": "une maison"})
    image_texts.save_proposal(folder, 0, image_texts.Proposal(fingerprint="f", fields=[]))
    drawing = next(iter(LayerGenerator.load_index(visuals).layers.values())).file
    beam_place.save_placement(
        visuals / "layers", drawing, beam_place.BeamPlacement(x1=0.1, y1=0.2, x2=0.3, y2=0.4, half=0.1)
    )
    scene2d_effects.write_seen(visuals, 1, [], {"snow": "pas de neige"})
    history._save(visuals, history.History(images={"scene_00": [history.Version(id="1", file="é.png")]}))
    task_log.append(folder, {"kind": "tâche", "n": 1})
    write_json_atomic(folder / "writer.json", {"é": [1, {"b": None}]})
    write_json_atomic(folder / "store.json", {"é": [1]}, newline=True, make_parents=True)
    hook = models.HookResult.model_validate_json((folder / rs.HOOK).read_text(encoding="utf-8"))
    hook.save(folder)
    segment = segments.SegmentEntry(key="k", frames=16, fps=10, file="scene_00.mp4", sha256="s", notes=["été"])
    (folder / "segments").mkdir()
    segments.SegmentsIndex(scenes={"0": segment}).save(folder / "segments")
    preview_state.PreviewState(temoin_settings(folder.parent), folder).record(0)
    record = proofreader.ProofreadingRecord(texts_hash="h")
    write_json_atomic(folder / proofreader.PROOFREADING, record.model_dump())
    write_json_atomic(
        folder / "themes.json", theme_suggester.SuggestedThemes(themes=[], requested=1).model_dump(mode="json")
    )
    store.save_config(store.AppConfig(workdir="é"))

    return {
        path.relative_to(folder).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(folder.rglob("*"))
        if path.is_file() and (path not in before or path.read_bytes() != before[path] or path.suffix == ".json")
    }


def _old_runs(settings: Settings, run_dir: Path, folder: Path) -> dict[str, Any]:
    """The same video as older versions left it: nothing validated; ``action`` for ``frame``, no ``essentials``."""
    found = {}
    for name in ("sans_validations", "anciens_champs"):
        old = folder / name / RUN
        shutil.copytree(run_dir, old)
        if name == "sans_validations":
            manifest = json.loads((old / rs.MANIFEST).read_text(encoding="utf-8"))
            for key in ("validations", "scene_validations", "forced_unlock"):
                manifest.pop(key, None)
            (old / rs.MANIFEST).write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        else:
            raw = json.loads((old / rs.SCRIPT).read_text(encoding="utf-8"))
            raw.pop("essentials", None)
            for scene in raw["scenes"]:
                scene["shot"]["action"] = scene["shot"].pop("frame")
            (old / rs.SCRIPT).write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
        _date(old)
        found[name] = _stages(settings, old)
    return found


@requires_ffmpeg
def test_a_finished_video_is_recognised_as_before(
    witness: tuple[Settings, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings, run_dir = witness
    found = {
        "run": _stages(settings, run_dir),
        "keys": _keys(settings, run_dir),
        "hashes": _hashes(run_dir),
        "detail": _detail(settings, run_dir),
        "old_runs": _old_runs(settings, run_dir, tmp_path / "old"),
        "saved_files": _saved_files(run_dir, tmp_path / "saved", monkeypatch),
    }
    text = json.dumps(found, ensure_ascii=False, indent=1, sort_keys=True).replace(str(tmp_path), "<tmp>") + "\n"
    if os.environ.get("REGENERATE_FROZEN"):
        EXPECTED.write_text(text, encoding="utf-8")
        pytest.skip("Valeurs figées réécrites")
    expected = json.loads(EXPECTED.read_text(encoding="utf-8"))
    actual = json.loads(text)
    for section, values in expected.items():
        for name, value in values.items():
            assert actual[section][name] == value, f"{section} > {name}"
    assert actual.keys() == expected.keys()


def test_the_witness_is_small_and_has_no_absolute_path() -> None:
    files = [p for p in FIXTURE.rglob("*") if p.is_file()]
    assert sum(p.stat().st_size for p in files) < 500_000
    for path in files:
        if path.suffix in (".json", ".md", ".txt", ".ass", ".jsonl"):
            assert not re.search(r'"/(tmp|home|root|Users)/', path.read_text(encoding="utf-8")), path.name
