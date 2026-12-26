"""Validation stage by stage: states, stale detection, ``--until`` and the ``validate`` command.

No network: Claude, ElevenLabs and Gemini are replaced as in test_pipeline.py.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

import pytest

from video_pipeline.app.cli import build_parser, run_command
from video_pipeline.core import run_state as rs
from video_pipeline.core.config import Settings
from video_pipeline.core.run_lock import RunLockedError, run_lock
from video_pipeline.core.timeline import WordTiming
from video_pipeline.engines.factcheck.fact_checker import ClaimCheck, FactCheckReport, script_hash
from video_pipeline.engines.hook import choice
from video_pipeline.engines.images.visuals.ai_image import GeminiImageGenerator
from video_pipeline.engines.voice.voice_generator import VoiceGenerator
from video_pipeline.workflow.fingerprints import fingerprint
from video_pipeline.workflow.pipeline import Pipeline
from video_pipeline.workflow.validation import for_screen, screen_label, stage_states, validate_stage

from .conftest import make_color_image, make_tone, requires_ffmpeg
from .test_pipeline import SCRIPT, FakeScriptGen

ORDER = ["script", "factcheck", "hook", "voice", "mood", "cast", "keyframes", "clips", "assemble", "publish"]


def statuses(run_dir: Path, settings: Settings) -> dict[str, str]:
    return {view.stage: view.status for view in stage_states(run_dir, settings)}


def reasons(run_dir: Path, settings: Settings) -> dict[str, str | None]:
    return {view.stage: view.stale_reason for view in stage_states(run_dir, settings)}


@pytest.fixture
def pipe(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Pipeline, dict[str, list[Any]]]:
    calls: dict[str, list[Any]] = {"tts": [], "images": []}

    def fake_tts(self: VoiceGenerator, text: str, path: Path) -> list[WordTiming]:
        calls["tts"].append(text)
        make_tone(path, 0.6)
        return [WordTiming(text=w, start=i * 0.1, end=i * 0.1 + 0.09) for i, w in enumerate(text.split())]

    def fake_image(self: GeminiImageGenerator, prompt: str, target: Path, references: list[Path] | None = None) -> Path:
        calls["images"].append(target.name.replace(".new.png", ""))
        target.parent.mkdir(parents=True, exist_ok=True)
        return make_color_image(target, ["red", "green", "blue", "white"][len(calls["images"]) % 4], "360x640")

    monkeypatch.setattr(VoiceGenerator, "_edge_tts", fake_tts)
    monkeypatch.setattr(GeminiImageGenerator, "generate", fake_image)
    settings = Settings()
    settings.use_elevenlabs = False
    settings.factcheck.enabled = False
    settings.gemini_api_key = "k"
    settings.clips.enabled = False
    settings.output_dir = tmp_path / "output"
    settings.assembler.ken_burns = False
    settings.assembler.music_path = str(tmp_path / "no-music.mp3")
    pipeline = Pipeline(settings)
    pipeline._script_gen = FakeScriptGen()  # type: ignore[assignment]
    return pipeline, calls


def _validate_in_order(settings: Settings, run_dir: Path, stages: list[str]) -> None:
    for stage in stages:
        validate_stage(run_dir, settings, stage)


@requires_ffmpeg
def test_new_run_starts_at_the_script(pipe: tuple[Pipeline, dict[str, list[Any]]]) -> None:
    pipeline, calls = pipe
    run_dir = pipeline.generate_assets("sujet", until="script")
    assert calls["tts"] == [] and calls["images"] == []
    got = statuses(run_dir, pipeline.settings)
    assert got["script"] == "to_validate"
    assert got["voice"] == "locked"  # earlier stage not validated: nothing to do yet
    assert got["cast"] == "locked"


@requires_ffmpeg
def test_until_stops_before_the_next_paid_stage(pipe: tuple[Pipeline, dict[str, list[Any]]]) -> None:
    pipeline, calls = pipe
    run_dir = pipeline.generate_assets("sujet", until="cast")
    assert len(calls["tts"]) == 3, "the voice is made up to the stage asked"
    assert calls["images"] == ["roi"], "only the character sheet, no key frame"
    assert not (run_dir / rs.VISUALS_DIR / "scene_00.png").exists()
    state = rs.RunState.load(run_dir)
    assert state.steps["visuals"].status == "pending"
    assert "personnages seuls" in (state.steps["visuals"].detail or "")


@requires_ffmpeg
def test_validation_needs_the_earlier_stages(pipe: tuple[Pipeline, dict[str, list[Any]]]) -> None:
    pipeline, _ = pipe
    run_dir = pipeline.generate_assets("sujet", until="voice")
    with pytest.raises(ValueError, match="Validez d'abord « Script »"):
        validate_stage(run_dir, pipeline.settings, "voice")
    with pytest.raises(ValueError, match="ne se valide pas"):
        validate_stage(run_dir, pipeline.settings, "publish")


@requires_ffmpeg
def test_revalidating_without_change_moves_nothing(pipe: tuple[Pipeline, dict[str, list[Any]]]) -> None:
    pipeline, _ = pipe
    run_dir = pipeline.generate_assets("sujet")
    settings = pipeline.settings
    _validate_in_order(settings, run_dir, ["script", "factcheck", "voice", "cast", "keyframes"])
    before = statuses(run_dir, settings)
    assert before["keyframes"] == "validated"
    # Reopen and validate again, several times, with nothing changed.
    for _ in range(2):
        validate_stage(run_dir, settings, "cast")
        validate_stage(run_dir, settings, "keyframes")
    assert statuses(run_dir, settings) == before


@requires_ffmpeg
def test_changed_frame_makes_only_the_key_frames_stale(pipe: tuple[Pipeline, dict[str, list[Any]]]) -> None:
    pipeline, _ = pipe
    run_dir = pipeline.generate_assets("sujet")
    settings = pipeline.settings
    _validate_in_order(settings, run_dir, ["script", "factcheck", "voice", "cast", "keyframes"])

    script = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))
    script["scenes"][1]["shot"]["frame"] = "the king stands in a new doorway"
    (run_dir / rs.SCRIPT).write_text(json.dumps(script), encoding="utf-8")

    got = statuses(run_dir, settings)
    assert got["keyframes"] == "stale"
    assert got["voice"] == "validated", "a frame does not change the voice"
    assert got["cast"] == "validated"
    assert reasons(run_dir, settings)["keyframes"] == "images à refaire : scènes 1"


@requires_ffmpeg
def test_replaced_character_makes_the_key_frames_stale(pipe: tuple[Pipeline, dict[str, list[Any]]]) -> None:
    pipeline, _ = pipe
    run_dir = pipeline.generate_assets("sujet")
    settings = pipeline.settings
    _validate_in_order(settings, run_dir, ["script", "factcheck", "voice", "cast", "keyframes"])

    make_color_image(run_dir / "visuals" / "cast" / "roi.jpg", "blue", "360x640")
    got = statuses(run_dir, settings)
    assert got["cast"] == "stale"
    assert got["keyframes"] == "stale"
    assert "Personnages modifié" in (reasons(run_dir, settings)["cast"] or "")


@requires_ffmpeg
def test_text_change_makes_fact_check_stale(pipe: tuple[Pipeline, dict[str, list[Any]]]) -> None:
    pipeline, _ = pipe
    settings = pipeline.settings
    # Made with the fact-check off (no web search in tests), then switched on with a report written by hand.
    run_dir = pipeline.generate_assets("sujet", until="voice")
    settings.factcheck.enabled = True
    raw = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))
    FactCheckReport(script_hash=script_hash(raw), checks=[], sources=[]).save(run_dir / rs.FACTCHECK)
    _validate_in_order(settings, run_dir, ["script", "factcheck"])
    assert statuses(run_dir, settings)["factcheck"] == "validated"

    raw["scenes"][0]["text"] = "Une autre première phrase, avec un chiffre : 1700."
    (run_dir / rs.SCRIPT).write_text(json.dumps(raw), encoding="utf-8")
    got = statuses(run_dir, settings)
    assert got["factcheck"] == "stale"
    assert got["script"] == "stale", "the script itself changed, so it must be checked again"


@requires_ffmpeg
def test_text_change_makes_the_voice_stale_with_elevenlabs_cache(
    pipe: tuple[Pipeline, dict[str, list[Any]]],
) -> None:
    pipeline, _ = pipe
    run_dir = pipeline.generate_assets("sujet", until="voice")
    settings = pipeline.settings
    # Simulate a take made by ElevenLabs: the cache key of the take is what the engine checks.
    settings.use_elevenlabs = True
    settings.elevenlabs_api_key = "k"
    generator = VoiceGenerator(settings)
    from video_pipeline.engines.voice.voice_generator import TAKE_DATA, compose_take

    texts = [scene["text"] for scene in SCRIPT["scenes"]]
    key = generator._take_key(compose_take(texts, generator.direction))
    (run_dir / rs.VOICE_DIR / TAKE_DATA).write_text(json.dumps({"key": key}), encoding="utf-8")

    _validate_in_order(settings, run_dir, ["script", "factcheck", "voice"])
    assert statuses(run_dir, settings)["voice"] == "validated"

    raw = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))
    raw["scenes"][1]["text"] = "Deuxième scène réécrite."
    (run_dir / rs.SCRIPT).write_text(json.dumps(raw), encoding="utf-8")
    got = statuses(run_dir, settings)
    assert got["voice"] == "stale"
    assert "toute la voix" in (reasons(run_dir, settings)["voice"] or "")


@requires_ffmpeg
def test_title_change_does_not_touch_the_images_or_the_voice(pipe: tuple[Pipeline, dict[str, list[Any]]]) -> None:
    pipeline, _ = pipe
    run_dir = pipeline.generate_assets("sujet")
    settings = pipeline.settings
    _validate_in_order(settings, run_dir, ["script", "factcheck", "voice", "cast", "keyframes"])
    raw = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))
    raw["hashtags"] = ["autre"]
    (run_dir / rs.SCRIPT).write_text(json.dumps(raw), encoding="utf-8")
    got = statuses(run_dir, settings)
    assert got["script"] == "stale"
    assert got["voice"] == "validated" and got["cast"] == "validated" and got["keyframes"] == "validated"


@requires_ffmpeg
def test_disabled_steps_are_done_only_once_run(pipe: tuple[Pipeline, dict[str, list[Any]]]) -> None:
    pipeline, _ = pipe
    run_dir = pipeline.generate_assets("sujet", until="script")
    settings = pipeline.settings
    assert fingerprint(run_dir, settings, "clips") is None
    assert statuses(run_dir, settings)["clips"] == "locked"


@requires_ffmpeg
def test_cli_validate_and_status_json(pipe: tuple[Pipeline, dict[str, list[Any]]]) -> None:
    pipeline, _ = pipe
    run_dir = pipeline.generate_assets("sujet", until="script")
    args = build_parser().parse_args(["validate", str(run_dir), "script"])
    result = run_command(args, pipeline.settings)
    assert {view["stage"]: view["status"] for view in result["stages"]}["script"] == "validated"

    data = pipeline.status_data(run_dir)
    assert [view["stage"] for view in data["stages"]] == ORDER
    assert data["stages"][0]["status"] == "validated"


@requires_ffmpeg
def test_plan_of_one_stage_counts_only_that_stage(pipe: tuple[Pipeline, dict[str, list[Any]]]) -> None:
    from video_pipeline.workflow.planning import plan_stage

    pipeline, _ = pipe
    run_dir = pipeline.generate_assets("sujet", until="cast")
    settings = pipeline.settings
    plan = plan_stage(run_dir, settings, "keyframes")
    assert [item.step for item in plan.items] == ["first_image", "visuals"]
    assert plan.items[1].count == 3, "the three key frames, not the voice nor the characters again"
    assert plan_stage(run_dir, settings, "assemble").items == []


@requires_ffmpeg
@pytest.mark.parametrize(
    ("until", "voices", "images"),
    [("script", 0, []), ("factcheck", 0, []), ("voice", 3, []), ("cast", 3, ["roi"])],
)
def test_until_calls_nothing_beyond_the_stage(
    pipe: tuple[Pipeline, dict[str, list[Any]]], until: str, voices: int, images: list[str]
) -> None:
    pipeline, calls = pipe
    pipeline.generate_assets("sujet", until=until)
    assert len(calls["tts"]) == voices
    assert calls["images"] == images


@requires_ffmpeg
def test_until_keyframes_draws_every_image(pipe: tuple[Pipeline, dict[str, list[Any]]]) -> None:
    pipeline, calls = pipe
    run_dir = pipeline.generate_assets("sujet", until="keyframes")
    assert len(calls["images"]) == 4, "one character sheet and three key frames"
    assert not (run_dir / rs.FINAL).exists(), "the clips and the final video are never made by --until"
    assert not (run_dir / "clips").exists()


@requires_ffmpeg
def test_a_stage_not_made_yet_cannot_be_validated(pipe: tuple[Pipeline, dict[str, list[Any]]]) -> None:
    pipeline, _ = pipe
    run_dir = pipeline.generate_assets("sujet", until="script")
    validate_stage(run_dir, pipeline.settings, "script")
    with pytest.raises(ValueError, match="pas encore faite"):
        validate_stage(run_dir, pipeline.settings, "factcheck")


@requires_ffmpeg
def test_false_claims_need_the_explicit_acceptance(pipe: tuple[Pipeline, dict[str, list[Any]]]) -> None:
    pipeline, _ = pipe
    settings = pipeline.settings
    run_dir = pipeline.generate_assets("sujet", until="voice")
    settings.factcheck.enabled = True
    raw = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))
    claim = ClaimCheck(
        scene=0, claim="Une date", verdict="false", explanation="Faux.", correction="", source_numbers=[]
    )
    FactCheckReport(script_hash=script_hash(raw), checks=[claim], sources=[]).save(run_dir / rs.FACTCHECK)
    validate_stage(run_dir, settings, "script")
    with pytest.raises(ValueError, match="Affirmations jugées fausses"):
        validate_stage(run_dir, settings, "factcheck")
    assert "factcheck" not in rs.RunState.load(run_dir).validations
    validate_stage(run_dir, settings, "factcheck", accept_factcheck=True)
    assert FactCheckReport.load(run_dir / rs.FACTCHECK).accepted_by_user is True
    assert statuses(run_dir, settings)["factcheck"] == "validated"


@requires_ffmpeg
def test_validate_takes_the_run_lock(pipe: tuple[Pipeline, dict[str, list[Any]]]) -> None:
    pipeline, _ = pipe
    run_dir = pipeline.generate_assets("sujet", until="script")
    errors: list[BaseException] = []

    def other_command() -> None:
        try:
            pipeline.validate(run_dir, "script")
        except RunLockedError as e:
            errors.append(e)

    # The lock is re-entrant within a thread, so the competing command runs in another one.
    with run_lock(run_dir, "other"):
        thread = threading.Thread(target=other_command)
        thread.start()
        thread.join()
    assert len(errors) == 1
    assert "script" not in rs.RunState.load(run_dir).validations
    pipeline.validate(run_dir, "script")
    assert "script" in rs.RunState.load(run_dir).validations


# --------------------------------------------------------------------------- exact rules and edges (#215)


def test_the_stage_after_the_last_is_none_and_every_other_has_one() -> None:
    from video_pipeline.workflow.validation import STAGES, next_stage

    assert next_stage(STAGES[-1]) is None
    assert next_stage(STAGES[-2]) == STAGES[-1]
    assert [next_stage(s) for s in STAGES[:-1]] == list(STAGES[1:])


def test_the_scenes_changed_by_a_fix_are_named_one_based_in_french() -> None:
    from video_pipeline.workflow.validation import _scenes_modified

    assert _scenes_modified([2]) == "scène 3 modifiée"
    assert _scenes_modified([0, 4]) == "scènes 1 et 5 modifiées"
    assert _scenes_modified([0, 2, 4]) == "scènes 1, 3 et 5 modifiées"


def test_the_automatic_montage_choices_are_left_out_of_the_fingerprint_only_while_automatic() -> None:
    from video_pipeline.core.assembly_options import AssemblyOptions
    from video_pipeline.workflow.fingerprints import _automatic_choices

    automatic = {"camera_moves", "transition_scenes", "depth_choices", "pauses", "speed"}
    assert _automatic_choices(AssemblyOptions()) == automatic
    chosen = AssemblyOptions(
        camera_moves={0: "in"}, depth_choices={0: "flat"}, transition_scenes=[1], pauses="none", speed=1.15
    )
    assert _automatic_choices(chosen) is None


def test_a_clips_stage_is_only_made_when_every_chosen_scene_has_its_clip(tmp_path: Path) -> None:
    from video_pipeline.workflow.fingerprints import selection_made

    clips = tmp_path / rs.CLIPS_DIR
    clips.mkdir()
    (clips / "index.json").write_text("not json", encoding="utf-8")
    assert selection_made(tmp_path) is True, "an unreadable index never hides the stage"
    (clips / "index.json").write_text(json.dumps({"selected": [], "scenes": {}}), encoding="utf-8")
    assert selection_made(tmp_path) is True, "an empty selection has nothing to make"
    pending = {"selected": [1], "scenes": {"1": {"key": "k", "status": "pending"}}}
    (clips / "index.json").write_text(json.dumps(pending), encoding="utf-8")
    assert selection_made(tmp_path) is False
    (clips / "index.json").write_text(json.dumps({"selected": [1], "scenes": {}}), encoding="utf-8")
    assert selection_made(tmp_path) is False, "a chosen scene with no entry has no clip"
    done = {"selected": [1], "scenes": {"1": {"key": "k", "status": "done"}}}
    (clips / "index.json").write_text(json.dumps(done), encoding="utf-8")
    assert selection_made(tmp_path) is True


def test_a_stage_that_was_not_validated_stays_so_after_a_fix(tmp_path: Path) -> None:
    from video_pipeline.core.run_state import RunState, Validation
    from video_pipeline.workflow.validation import revalidate_after_edit

    settings = Settings()
    settings.factcheck.enabled = False
    run = RunState(topic="t")
    run.save(tmp_path)
    revalidate_after_edit(tmp_path, settings, "factcheck")
    assert "factcheck" not in RunState.load(tmp_path).validations
    run.validations["factcheck"] = Validation(fingerprint="old")
    run.save(tmp_path)
    revalidate_after_edit(tmp_path, settings, "factcheck")
    assert RunState.load(tmp_path).validations["factcheck"].fingerprint != "old"
    with pytest.raises(ValueError, match="Étape inconnue"):
        revalidate_after_edit(tmp_path, settings, "nope")


def _hook_state(monkeypatch: pytest.MonkeyPatch, status: str, scenes: list[int], problems: list[str]) -> None:
    from video_pipeline.workflow import validation

    monkeypatch.setattr(validation, "read_choice", lambda run_dir: None)
    monkeypatch.setattr(
        validation,
        "reverification",
        lambda run_dir, chosen: choice.Reverification(status=status, scenes=scenes, problems=problems),  # type: ignore[arg-type]
    )


def test_a_hook_that_changed_scenes_asks_to_check_them_again_naming_them_one_based(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from video_pipeline.workflow.validation import _settle_hook

    _hook_state(monkeypatch, "pending", [0, 2], [])
    with pytest.raises(ValueError, match=r"La scène 1, 3 a changé avec l'accroche"):
        _settle_hook(tmp_path, Settings(), accept=False)


def test_a_contested_claim_of_the_hook_only_passes_when_the_person_keeps_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from video_pipeline.workflow.validation import _settle_hook

    _hook_state(monkeypatch, "contested", [0], ["Scène 1 : à vérifier."])
    with pytest.raises(ValueError, match=r"n.est pas confirmée : Scène 1 : à vérifier\."):
        _settle_hook(tmp_path, Settings(), accept=False)
    report = FactCheckReport(script_hash="h", checks=[], sources=[])
    report.save(tmp_path / rs.FACTCHECK)
    _settle_hook(tmp_path, Settings(), accept=True)
    assert FactCheckReport.load(tmp_path / rs.FACTCHECK).accepted_by_user is True
    assert (tmp_path / rs.FACTCHECK_REPORT).exists(), "the readable report is rewritten with the decision"


def test_the_hook_stage_is_skipped_when_switched_off_or_for_a_run_that_already_went_further(
    tmp_path: Path,
) -> None:
    from video_pipeline.core.run_state import RunState, Validation
    from video_pipeline.workflow.fingerprints import is_hook_skipped

    settings = Settings()
    settings.hook.enabled = False
    assert is_hook_skipped(tmp_path, settings) is True
    settings.hook.enabled = True
    assert is_hook_skipped(tmp_path, settings) is False, "no manifest: nothing says the run went further"
    run = RunState(topic="t")
    run.save(tmp_path)
    assert is_hook_skipped(tmp_path, settings) is False, "a new run does the hook stage"
    run.validations["voice"] = Validation(fingerprint="x")
    run.save(tmp_path)
    assert is_hook_skipped(tmp_path, settings) is True, "a later stage was validated before the hook stage existed"
    del run.validations["voice"]
    run.save(tmp_path)
    (tmp_path / rs.VOICE).write_bytes(b"x")
    assert is_hook_skipped(tmp_path, settings) is True, "a run whose voice exists keeps its path"
    (tmp_path / rs.HOOK).write_text("{}", encoding="utf-8")
    assert is_hook_skipped(tmp_path, settings) is False, "a hook.json brings the stage back"
    (tmp_path / rs.HOOK).unlink()
    (tmp_path / "hook_choice.json").write_text("{}", encoding="utf-8")
    assert is_hook_skipped(tmp_path, settings) is False, "so does a hook choice"


def test_the_fingerprint_of_the_clips_stage_when_clips_are_switched_off_or_not_made_yet(tmp_path: Path) -> None:
    from video_pipeline.core.run_state import RunState
    from video_pipeline.workflow.fingerprints import fingerprint

    run = RunState(topic="t")
    run.save(tmp_path)
    (tmp_path / rs.SCRIPT).write_text(json.dumps({"scenes": []}), encoding="utf-8")
    settings = Settings()
    settings.clips.enabled = False
    assert fingerprint(tmp_path, settings, "clips") is None, "switched off and never run: nothing to validate"
    run.steps["clips"].status = "done"
    run.save(tmp_path)
    assert fingerprint(tmp_path, settings, "clips")
    settings.clips.enabled = True
    assert fingerprint(tmp_path, settings, "clips") is None, "enabled but no clips/index.json yet"


def test_the_legacy_title_values_of_the_montage_fingerprint_never_change() -> None:
    from video_pipeline.workflow.fingerprints import _LEGACY_TITLE_SETTINGS

    # A Montage validated before the title option was removed (#191) must stay validated: these are the values it
    # was fingerprinted with.
    assert _LEGACY_TITLE_SETTINGS == {"title_font_size": 70, "title_margin_v": 260, "title_seconds": 2.0}


def test_the_app_names_one_scenes_step() -> None:
    assert for_screen("Validez d'abord « Images clés » : …") == "Validez d'abord « Scènes » : …"
    assert for_screen("Images clés a changé depuis la validation") == "Les scènes ont changé depuis la validation"
    assert for_screen("« Animation » de la scène 2") == "« Animation » de la scène 2"  # a part of a scene
    assert screen_label("clips") == "Scènes" and screen_label("voice") == "Voix"
