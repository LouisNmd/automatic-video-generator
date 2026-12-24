"""``regenerate <run> motion``: Claude writes the motion of the scenes that have none, nothing else.

No image and no clip is made or paid for, a motion written by hand is kept unless forced, and the script
is only saved when every asked scene passes the rules.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from video_pipeline.core import run_state as rs
from video_pipeline.core.config import Settings
from video_pipeline.engines.script.motion_writer import MAX_HINT_CHARS, MotionBatch, MotionWriter, SceneMotion
from video_pipeline.workflow.pipeline import Pipeline

EXAMPLE: dict[str, Any] = json.loads(Path("examples/script_example.json").read_text(encoding="utf-8"))
GOOD = "The king lifts his pen, holds it still for a moment, and his eyes slowly close."


class FakeLLM:
    def __init__(self, answers: list[MotionBatch]) -> None:
        self.answers = list(answers)
        self.prompts: list[str] = []

    def parse(self, system: str, user: str, schema: type, **_: Any) -> Any:
        self.prompts.append(user)
        return self.answers.pop(0)


def _batch(texts: dict[int, str]) -> MotionBatch:
    return MotionBatch(scenes=[SceneMotion(index=i, motion=text) for i, text in texts.items()])


def _run(tmp_path: Path, raw: dict[str, Any]) -> Path:
    run = tmp_path / "run"
    run.mkdir()
    (run / rs.SCRIPT).write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    return run


def _pipeline(llm: FakeLLM) -> Pipeline:
    pipeline = Pipeline(Settings())
    pipeline._motion_writer = MotionWriter(Settings(), llm=llm)  # type: ignore[arg-type]
    return pipeline


def _all(texts: str) -> dict[int, str]:
    return {i: texts for i in range(len(EXAMPLE["scenes"]))}


def test_writes_the_motion_of_every_scene_and_keeps_the_rest(tmp_path: Path) -> None:
    raw = copy.deepcopy(EXAMPLE)
    raw["scenes"][0]["image_prompt"] = "A quiet royal study at dawn."
    run = _run(tmp_path, raw)
    original_text = (run / rs.SCRIPT).read_text(encoding="utf-8")
    llm = FakeLLM([_batch(_all(GOOD))])

    _pipeline(llm).write_motion(run)

    saved = json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))
    for before, after in zip(EXAMPLE["scenes"], saved["scenes"], strict=True):
        assert after["shot"]["frame"] == before["shot"]["action"], "the old action is the frame"
        assert after["shot"]["motion"] == GOOD
        assert "action" not in after["shot"]
        assert after["text"] == before["text"]
    assert saved["scenes"][0]["image_prompt"] == "A quiet royal study at dawn.", "a user prompt is kept"
    assert (run / rs.SCRIPT_ORIGINAL).read_text(encoding="utf-8") == original_text, "the first version is kept"
    assert len(llm.prompts) == 1, "one call for every scene"


def test_no_image_and_no_clip_is_made(tmp_path: Path) -> None:
    run = _run(tmp_path, copy.deepcopy(EXAMPLE))
    _pipeline(FakeLLM([_batch(_all(GOOD))])).write_motion(run)
    assert not (run / "visuals").exists()
    assert not (run / "clips").exists()


def test_a_motion_written_by_hand_is_kept_unless_forced(tmp_path: Path) -> None:
    raw = copy.deepcopy(EXAMPLE)
    raw["scenes"][0]["shot"]["motion"] = "The user wrote this movement by hand."
    run = _run(tmp_path, raw)

    kept = FakeLLM([])
    _pipeline(kept).write_motion(run, scenes={0})
    assert kept.prompts == [], "no call: the scene already has a motion"
    assert json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))["scenes"][0]["shot"]["motion"].startswith(
        "The user"
    )

    forced = FakeLLM([_batch({0: GOOD})])
    _pipeline(forced).write_motion(run, scenes={0}, force=True)
    assert json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))["scenes"][0]["shot"]["motion"] == GOOD


def test_a_motion_breaking_a_rule_is_asked_again_with_the_problem(tmp_path: Path) -> None:
    run = _run(tmp_path, copy.deepcopy(EXAMPLE))
    too_short = _all("The king waves.")
    llm = FakeLLM([_batch(too_short), _batch({i: GOOD for i in too_short})])

    _pipeline(llm).write_motion(run)

    assert "shot.motion" not in llm.prompts[0]
    assert "ta version précédente" in llm.prompts[1]
    assert "3 mots" in llm.prompts[1], "the problem is told back to Claude"
    assert json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))["scenes"][0]["shot"]["motion"] == GOOD


def test_when_no_attempt_passes_nothing_is_written(tmp_path: Path) -> None:
    run = _run(tmp_path, copy.deepcopy(EXAMPLE))
    before = (run / rs.SCRIPT).read_text(encoding="utf-8")
    llm = FakeLLM([_batch(_all("Waves."))] * 3)

    with pytest.raises(RuntimeError, match="Rien n'a été écrit"):
        _pipeline(llm).write_motion(run)

    assert (run / rs.SCRIPT).read_text(encoding="utf-8") == before
    assert not (run / rs.SCRIPT_ORIGINAL).exists()


def test_an_unknown_scene_is_refused(tmp_path: Path) -> None:
    run = _run(tmp_path, copy.deepcopy(EXAMPLE))
    with pytest.raises(ValueError, match="Scènes inconnues : 99"):
        _pipeline(FakeLLM([])).write_motion(run, scenes={99})


def test_the_hint_reaches_claude_and_the_proposal_is_not_saved(tmp_path: Path) -> None:
    """``--propose``: the rewrite comes back to the app, the script on disk is untouched."""
    raw = copy.deepcopy(EXAMPLE)
    for scene in raw["scenes"]:
        scene["shot"]["motion"] = "An old motion, written by hand, that should stay until the person saves."
    run = _run(tmp_path, raw)
    before = (run / rs.SCRIPT).read_text(encoding="utf-8")
    llm = FakeLLM([_batch({1: GOOD})])
    result = _pipeline(llm).write_motion(run, {1}, hint="plus de mouvement de la foule", propose=True)

    assert result == {"motions": {"1": GOOD}, "motions_fr": {"1": ""}}
    assert "plus de mouvement de la foule" in llm.prompts[0]
    assert (run / rs.SCRIPT).read_text(encoding="utf-8") == before, "nothing is saved by a proposal"
    assert not (run / rs.SCRIPT_ORIGINAL).exists()


def test_a_hint_is_length_limited_on_the_command_line(tmp_path: Path) -> None:
    from video_pipeline.app.cli import build_parser, run_command
    from video_pipeline.core.config import Settings as _Settings

    run = _run(tmp_path, copy.deepcopy(EXAMPLE))
    args = build_parser().parse_args(
        ["regenerate", str(run), "motion", "--scene", "0", "--hint", "x" * (MAX_HINT_CHARS + 1)]
    )
    with pytest.raises(ValueError, match="300 au plus"):
        run_command(args, _Settings())
