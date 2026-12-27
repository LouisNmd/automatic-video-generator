"""All in one go (#527): from the subject to the assembled video, with fake services."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from video_pipeline.app.cli import build_parser, run_command
from video_pipeline.core import run_state as rs
from video_pipeline.core.config import Settings
from video_pipeline.core.timeline import WordTiming
from video_pipeline.engines.factcheck.fact_checker import (
    ClaimCheck,
    FactChecker,
    FactCheckReport,
    scene_hashes,
    script_hash,
)
from video_pipeline.engines.hook.choice import read_choice
from video_pipeline.engines.images.visuals.ai_image import GeminiImageGenerator
from video_pipeline.engines.script import coherence
from video_pipeline.engines.voice.voice_generator import VoiceGenerator
from video_pipeline.workflow import auto, first_image, writing
from video_pipeline.workflow.auto_state import AutoState
from video_pipeline.workflow.pipeline import Pipeline
from video_pipeline.workflow.planning import plan_auto
from video_pipeline.workflow.validation import stage_states, validate_stage

from .conftest import make_color_image, make_tone, requires_ffmpeg
from .test_hook_stage import make_run
from .test_pipeline import FakeScriptGen

pytestmark = [pytest.mark.slow, requires_ffmpeg]

WRONG = "Une date"


class Services:
    """The paid services, faked, and what was asked of them."""

    def __init__(self) -> None:
        self.tts: list[str] = []
        self.images: list[str] = []
        self.checks = 0
        self.rewrites = 0
        self.coherence = 0
        #: How many searches still answer « false » for the first scene.
        self.false_searches = 0
        self.coherent = True
        self.subject_holds = True
        self.failing_image = ""
        self.titles_fail = False


@pytest.fixture
def services(monkeypatch: pytest.MonkeyPatch) -> Services:
    fake = Services()

    def tts(self: VoiceGenerator, text: str, path: Path) -> list[WordTiming]:
        fake.tts.append(text)
        make_tone(path, 0.6)
        return [WordTiming(text=w, start=i * 0.1, end=i * 0.1 + 0.09) for i, w in enumerate(text.split())]

    def image(self: GeminiImageGenerator, prompt: str, target: Path, references: list[Path] | None = None) -> Path:
        name = target.name.replace(".new.png", "")
        if name == fake.failing_image:
            raise ValueError("refusé")
        fake.images.append(name)
        target.parent.mkdir(parents=True, exist_ok=True)
        return make_color_image(target, ["red", "green", "blue", "white"][len(fake.images) % 4], "360x640")

    def check(self: FactChecker, script: dict[str, Any], previous: FactCheckReport | None = None) -> FactCheckReport:
        fake.checks += 1
        verdict = "false" if fake.false_searches > 0 else "confirmed"
        fake.false_searches -= 1
        claim = ClaimCheck(
            scene=0, claim=WRONG, verdict=verdict, explanation="Selon la source.", correction="", source_numbers=[]
        )
        return FactCheckReport(
            script_hash=script_hash(script), checks=[claim], sources=[], scene_hashes=scene_hashes(script)
        )

    def rewrite(settings: Settings, run_dir: Path, asked: str, include_points: bool = True) -> dict[str, Any]:
        fake.rewrites += 1
        scenes = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))["scenes"]
        after = f"Le roi mange un sandwich corrigé {fake.rewrites}."
        return {"scenes": [{"index": 0, "before": scenes[0]["text"], "after": after}]}

    def judge(llm: Any, settings: Settings, topic: str, before: Any, after: Any) -> coherence.Coherence:
        fake.coherence += 1
        return coherence.Coherence(
            scenes_follow=fake.coherent,
            all_introduced=True,
            hook_and_payoff_hold=True,
            subject_holds=fake.subject_holds,
            reproaches=[] if fake.coherent and fake.subject_holds else ["La chute ne répond plus."],
            essentials=None,
            plan=None,
        )

    def titles(self: Pipeline, run_dir: Path) -> dict[str, Any]:
        if fake.titles_fail:
            raise ValueError("pas de titre")
        return {"ok": True}

    monkeypatch.setattr(VoiceGenerator, "_edge_tts", tts)
    monkeypatch.setattr(GeminiImageGenerator, "generate", image)
    monkeypatch.setattr(FactChecker, "check", check)
    monkeypatch.setattr(writing, "rewrite_points", rewrite)
    monkeypatch.setattr(coherence, "check", judge)
    monkeypatch.setattr(first_image, "apply", lambda run_dir, settings, raw, explicit=False: raw)
    monkeypatch.setattr(Pipeline, "titles", titles)
    monkeypatch.setattr(Pipeline, "prepare_diagram", lambda self, run_dir: {})
    return fake


@pytest.fixture
def pipe(tmp_path: Path, services: Services) -> Pipeline:
    settings = Settings()
    settings.use_elevenlabs = False
    settings.hook.enabled = False
    settings.anthropic_api_key = "k"
    settings.gemini_api_key = "k"
    settings.clips.enabled = False
    settings.output_dir = tmp_path / "output"
    settings.assembler.ken_burns = False
    settings.assembler.music_path = str(tmp_path / "no-music.mp3")
    pipeline = Pipeline(settings)
    pipeline._script_gen = FakeScriptGen()  # type: ignore[assignment]
    return pipeline


def _generate(pipe: Pipeline, *args: str) -> Path:
    parsed = build_parser().parse_args(["generate", "Le roi et le sandwich", "--auto", *args])
    made = run_command(parsed, pipe.settings)
    assert isinstance(made, Path)
    return made


def _new(pipe: Pipeline) -> Path:
    return pipe.generate_assets("Le roi et le sandwich", until="script")


def _state(run_dir: Path) -> AutoState:
    state = AutoState.load(run_dir)
    assert state is not None
    return state


@pytest.fixture(autouse=True)
def shared_script(monkeypatch: pytest.MonkeyPatch) -> None:
    """``generate --auto`` builds its own pipeline: the writer is faked on the class."""
    monkeypatch.setattr(Pipeline, "script_gen", property(lambda self: FakeScriptGen()))


def test_one_command_goes_from_the_subject_to_the_video(pipe: Pipeline, services: Services) -> None:
    run_dir = auto.run_auto(pipe, _new(pipe))
    assert (run_dir / rs.FINAL).exists()
    assert not list((run_dir / rs.CLIPS_DIR).glob("*.mp4"))
    views = {view.stage: view for view in stage_states(run_dir, pipe.settings)}
    for stage in ("script", "factcheck", "voice", "mood", "cast", "keyframes", "assemble"):
        assert (views[stage].status, views[stage].auto) == ("validated", True), (stage, views[stage].stale_reason)
    state = _state(run_dir)
    assert state.state == "done" and state.step_number == state.steps == len(auto.STEPS)
    assert rs.RunState.load(run_dir).published == {}


def test_the_persons_validation_replaces_the_automatic_one(pipe: Pipeline) -> None:
    run_dir = auto.run_auto(pipe, _new(pipe))
    validate_stage(run_dir, pipe.settings, "script")
    views = {view.stage: view for view in stage_states(run_dir, pipe.settings)}
    assert views["script"].auto is False and views["voice"].auto is True


def test_a_false_claim_is_rewritten_checked_for_coherence_then_searched_again(
    pipe: Pipeline, services: Services
) -> None:
    services.false_searches = 1
    run_dir = auto.run_auto(pipe, _new(pipe))
    assert (services.rewrites, services.coherence, services.checks) == (1, 1, 2)
    text = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))["scenes"][0]["text"]
    assert text == "Le roi mange un sandwich corrigé 1."
    assert (run_dir / "script.original.json").exists()
    assert any(item.scene == 0 and "Après : « " in item.text for item in _state(run_dir).review)
    assert FactCheckReport.load(run_dir / rs.FACTCHECK).accepted_by_user is False  # type: ignore[union-attr]


@pytest.mark.parametrize(
    ("coherent", "holds", "rewrites"), [(False, True, 2), (True, False, 1)], ids=["incoherent", "collapsed"]
)
def test_a_story_that_does_not_hold_stops_before_anything_else_is_paid(
    pipe: Pipeline, services: Services, coherent: bool, holds: bool, rewrites: int
) -> None:
    services.false_searches, services.coherent, services.subject_holds = 1, coherent, holds
    run_dir = _new(pipe)
    before = (run_dir / rs.SCRIPT).read_bytes()
    with pytest.raises(auto.AutoStopped, match="Rien n'a été payé pour la voix ni les images"):
        auto.run_auto(pipe, run_dir)
    assert services.rewrites == rewrites and services.checks == 1
    assert not services.tts and not services.images
    assert (run_dir / rs.SCRIPT).read_bytes() == before
    state = _state(run_dir)
    assert (state.state, state.stop_step) == ("stopped", "factcheck")


def test_a_claim_still_false_after_the_correction_stops(pipe: Pipeline, services: Services) -> None:
    services.false_searches = 5
    with pytest.raises(auto.AutoStopped, match="restent jugées fausses"):
        auto.run_auto(pipe, _new(pipe))
    assert not services.tts and not services.images and services.rewrites == 1


def test_running_again_after_a_stop_pays_nothing_twice(pipe: Pipeline, services: Services) -> None:
    services.failing_image = "scene_01"
    run_dir = _new(pipe)
    with pytest.raises(auto.AutoStopped):
        auto.run_auto(pipe, run_dir)
    assert not (run_dir / rs.FINAL).exists()
    done = (list(services.tts), list(services.images), services.checks)
    services.failing_image = ""
    auto.run_auto(pipe, run_dir)
    assert services.tts == done[0] and services.checks == done[2]
    assert services.images == [*done[1], "scene_01"]
    assert (run_dir / rs.FINAL).exists() and _state(run_dir).state == "done"


def test_what_the_person_did_is_left_alone(pipe: Pipeline, services: Services) -> None:
    run_dir = pipe.generate_assets("Le roi et le sandwich", until="voice")
    validate_stage(run_dir, pipe.settings, "script")
    (run_dir / rs.VISUALS_DIR).mkdir(exist_ok=True)
    dropped = make_color_image(run_dir / rs.VISUALS_DIR / "scene_01.png", "black", "360x640")
    mine = dropped.read_bytes()
    services.tts.clear()
    auto.run_auto(pipe, run_dir)
    views = {view.stage: view for view in stage_states(run_dir, pipe.settings)}
    assert views["script"].auto is False and not services.tts
    assert dropped.read_bytes() == mine and "scene_01" not in services.images


def test_a_hook_search_that_fails_keeps_the_scripts_hook(pipe: Pipeline, monkeypatch: pytest.MonkeyPatch) -> None:
    pipe.settings.hook.enabled = True
    asked: list[int] = []

    def fail(self: Pipeline, run_dir: Path) -> dict[str, Any]:
        asked.append(1)
        return {"ok": False, "warning": "rien trouvé"}

    monkeypatch.setattr(Pipeline, "hook", fail)
    run_dir = auto.run_auto(pipe, _new(pipe))
    assert len(asked) == 2 and (run_dir / rs.FINAL).exists()
    assert any(item.step == "hook" for item in _state(run_dir).review)


def test_titles_that_fail_do_not_stop_and_the_cost_over_the_quote_is_written(
    pipe: Pipeline, services: Services, monkeypatch: pytest.MonkeyPatch
) -> None:
    services.titles_fail = True
    monkeypatch.setattr("video_pipeline.workflow.auto_state.total_cost", lambda run_dir: 0.0)
    run_dir = _new(pipe)
    costs = iter([0.0])
    monkeypatch.setattr("video_pipeline.workflow.auto.total_cost", lambda _: next(costs))
    monkeypatch.setattr("video_pipeline.workflow.auto_state.total_cost", lambda _: 99.0)
    auto.run_auto(pipe, run_dir)
    state = _state(run_dir)
    assert state.over_budget and state.spent_usd == 99.0 and state.state == "done"
    assert any(item.step == "titles" for item in state.review)


def test_a_missing_key_stops_before_anything_is_paid(pipe: Pipeline, services: Services) -> None:
    pipe.settings.gemini_api_key = ""
    with pytest.raises(auto.AutoStopped, match="GEMINI_API_KEY"):
        auto.run_auto(pipe, _new(pipe))
    assert not services.tts and not services.images and not services.checks


def test_the_quote_counts_the_rewrites_in_its_high_bound_only(pipe: Pipeline) -> None:
    plan = plan_auto(_new(pipe), pipe.settings)
    corrections = next(item for item in plan.items if item.step == "corrections")
    assert corrections.usd_low == 0 and corrections.usd_high > 0 and plan.usd_high > plan.usd_low
    assert plan.notes == ["Aucun clip animé. Rien n'est publié."]


def test_auto_and_until_cannot_be_asked_together() -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args(["generate", "x", "--auto", "--until", "voice"])


def _hook_run(tmp_path: Path, pipe: Pipeline) -> Path:
    """A run whose search already found its finalists, up to « Accroche »."""
    pipe.settings.hook.enabled = True
    run_dir = make_run(tmp_path)
    for stage in ("script", "factcheck"):
        validate_stage(run_dir, pipe.settings, stage)
    return run_dir


def test_the_first_finalist_is_taken_with_only_its_essential_edit(tmp_path: Path, pipe: Pipeline) -> None:
    run_dir = _hook_run(tmp_path, pipe)
    chain = auto.AutoRun(pipe, run_dir)
    chain._hook()
    choice = read_choice(run_dir)
    assert choice is not None and (choice.kind, choice.accepted_edits) == ("finalist", [0])
    views = {view.stage: view for view in stage_states(run_dir, pipe.settings)}
    assert (views["hook"].status, views["hook"].auto) == ("validated", True)


def test_a_finalist_whose_fact_is_judged_false_gives_back_the_scripts_hook(
    tmp_path: Path, pipe: Pipeline, services: Services
) -> None:
    run_dir = _hook_run(tmp_path, pipe)
    before = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))
    services.false_searches = 1
    chain = auto.AutoRun(pipe, run_dir)
    chain._hook()
    choice = read_choice(run_dir)
    assert choice is not None and choice.kind == "current"
    assert json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8")) == before
    assert [item.step for item in chain.state.review] == ["hook"]
