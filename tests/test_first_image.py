"""The dedicated plan of the first image (#467): when it is written, and what it never touches."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from video_pipeline.core import run_state as rs
from video_pipeline.core.config import Settings
from video_pipeline.core.script_models import Shot, Staging
from video_pipeline.engines.images.first_image import FirstImage, Idea, _Answer
from video_pipeline.engines.images.image_texts import TRANSLATIONS
from video_pipeline.workflow import editing, first_image, planning
from video_pipeline.workflow.validation import stage_states, validate_stage

EXAMPLE: dict[str, Any] = json.loads(Path("examples/script_example.json").read_text(encoding="utf-8"))
FRAME = "Wide shot: a tiny man under a gigantic iron key falling towards him"


@pytest.fixture
def settings() -> Settings:
    return Settings()


@pytest.fixture
def run(tmp_path: Path) -> Path:
    (tmp_path / rs.SCRIPT).write_text(json.dumps(EXAMPLE, ensure_ascii=False), encoding="utf-8")
    rs.RunState(topic="x").save(tmp_path)
    return tmp_path


class Claude:
    """Answers the plan asked for; counts the calls."""

    def __init__(self, staging: Staging | None = None, fails: bool = False) -> None:
        self.calls: list[str] = []
        self.fails = fails
        self.staging = staging

    def parse(self, system: str, user: str, schema: type, **_: Any) -> _Answer:
        self.calls.append(user)
        if self.fails:
            raise ValueError("réponse coupée")
        current = EXAMPLE["scenes"][0].get("staging")
        staging = self.staging or Staging.model_validate(current or {"subject": "object", "object": "a key"})
        characters = [] if staging.subject == "object" else EXAMPLE["scenes"][0]["shot"]["characters"]
        shot = Shot(
            frame=FRAME,
            motion="The huge key drops at once towards the small man below.",
            characters=characters,
            camera="static",
            light="dawn",
        )
        ideas = [Idea(sentence=f"idée {n}", means="échelle") for n in range(3)]
        return _Answer(ideas=ideas, kept=1, why="la plus étrange", description_fr="Une clé géante.", shot=shot,
                       staging=staging)  # fmt: skip


@pytest.fixture
def claude(monkeypatch: pytest.MonkeyPatch) -> Claude:
    fake = Claude()
    monkeypatch.setattr("video_pipeline.engines.images.first_image.LLMClient", lambda _: fake)
    return fake


def script(run: Path) -> dict[str, Any]:
    return json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))


def drawn(run: Path, index: int = 0) -> None:
    visuals = run / rs.VISUALS_DIR
    visuals.mkdir(exist_ok=True)
    (visuals / f"scene_{index:02d}.png").write_bytes(b"png")


def recorded(run: Path, index: int = 0) -> None:
    """The image the program drew (an unknown file would be taken for one dropped by hand)."""
    drawn(run, index)
    from video_pipeline.core.hashing import sha256_file

    visuals = run / rs.VISUALS_DIR
    path = visuals / f"scene_{index:02d}.png"
    entry = {"key": "k", "file": path.name, "sha256": sha256_file(path)}
    (visuals / "index.json").write_text(json.dumps({"cast": {}, "scenes": {str(index): entry}}), encoding="utf-8")


def test_the_first_drawing_writes_the_plan_once_and_keeps_the_script_validated(
    run: Path, settings: Settings, claude: Claude
) -> None:
    validate_stage(run, settings, "script")

    new = first_image.apply(run, settings, script(run), explicit=False)

    assert new["scenes"][0]["shot"]["frame"] == FRAME == script(run)["scenes"][0]["shot"]["frame"]
    assert new["scenes"][1] == EXAMPLE["scenes"][1] and new["scenes"][0]["text"] == EXAMPLE["scenes"][0]["text"]
    assert len(claude.calls) == 1
    assert "La phrase est écrite à l'écran entre" in claude.calls[0]
    record = FirstImage.load(run)
    assert record is not None and len(record.written.ideas) == 3
    assert "Une clé géante." in (run / rs.VISUALS_DIR / TRANSLATIONS).read_text(encoding="utf-8")
    assert next(s for s in stage_states(run, settings) if s.stage == "script").status == "validated"


def test_drawing_again_reuses_the_plan(run: Path, settings: Settings, claude: Claude) -> None:
    first_image.apply(run, settings, script(run), explicit=False)
    recorded(run)

    first_image.apply(run, settings, script(run), explicit=True)
    first_image.apply(run, settings, script(run), explicit=True)

    assert len(claude.calls) == 1


def test_an_existing_video_changes_only_when_its_image_is_drawn_again(
    run: Path, settings: Settings, claude: Claude
) -> None:
    recorded(run)
    before = (run / rs.SCRIPT).read_bytes()

    assert first_image.due(run, settings, script(run), explicit=False) is None
    first_image.apply(run, settings, script(run), explicit=False)
    assert (run / rs.SCRIPT).read_bytes() == before and not claude.calls
    assert first_image.due(run, settings, script(run), explicit=True) == "call"


def test_a_new_sentence_gets_a_new_plan_at_the_next_drawing(run: Path, settings: Settings, claude: Claude) -> None:
    first_image.apply(run, settings, script(run), explicit=False)
    recorded(run)
    raw = script(run)
    raw["scenes"][0]["text"] = "Une autre phrase d'accroche."
    editing.save_edited(run, settings, script(run), raw)

    assert first_image.due(run, settings, script(run), explicit=False) == "call"


@pytest.mark.parametrize("owned", ["plan", "prompt", "picture", "clip", "switched off"])
def test_what_the_person_owns_is_never_replaced(run: Path, settings: Settings, claude: Claude, owned: str) -> None:
    raw = script(run)
    if owned == "plan":
        raw["scenes"][0]["shot"]["frame"] = "My own frame."
        editing.save_edited(run, settings, script(run), raw)
    elif owned == "prompt":
        raw["scenes"][0]["image_prompt"] = "My own prompt."
        editing.save_edited(run, settings, script(run), raw)
    elif owned == "picture":
        drawn(run)  # in no index: dropped by hand
    elif owned == "clip":
        (run / rs.CLIPS_DIR).mkdir()
        (run / rs.CLIPS_DIR / "scene_00.mp4").write_bytes(b"mp4")
    else:
        settings.visuals.first_image = False
    before = (run / rs.SCRIPT).read_bytes()

    first_image.apply(run, settings, script(run), explicit=True)

    assert (run / rs.SCRIPT).read_bytes() == before and not claude.calls


def test_a_failure_never_blocks_and_is_tried_again(run: Path, settings: Settings, claude: Claude) -> None:
    claude.fails = True
    before = (run / rs.SCRIPT).read_bytes()

    new = first_image.apply(run, settings, script(run), explicit=False)

    assert new == json.loads(before) and (run / rs.SCRIPT).read_bytes() == before
    assert FirstImage.load(run) is None
    assert first_image.due(run, settings, script(run), explicit=True) == "call"


def test_no_other_drawn_scene_would_be_drawn_again(run: Path, settings: Settings, claude: Claude) -> None:
    """Changing the plan type of scene 1 moves the types and the lights counted after it."""
    for i in range(1, len(EXAMPLE["scenes"])):
        drawn(run, i)
    visuals = run / rs.VISUALS_DIR
    before = first_image._requests(settings, first_image.load_script(script(run)), visuals)
    for staging in (
        Staging(subject="object", action="none", framing="close_up", object="a key", decor="a table"),
        Staging(subject="scenery", action="none", framing="wide", decor="a harbour"),
        Staging(subject="character", action="reacts", framing="close_up", decor="a harbour"),
    ):
        claude.staging = staging
        (run / "first_image.json").unlink(missing_ok=True)
        (run / rs.SCRIPT).write_text(json.dumps(EXAMPLE, ensure_ascii=False), encoding="utf-8")
        (run / "script.original.json").unlink(missing_ok=True)

        first_image.apply(run, settings, script(run), explicit=True)

        after = first_image._requests(settings, first_image.load_script(script(run)), visuals)
        assert {i: r for i, r in after.items() if i} == {i: r for i, r in before.items() if i}


def lines(plan: planning.Plan) -> list[str]:
    return [item.label for item in plan.items if item.step == "first_image"]


def test_the_2d_estimate_adds_the_line_only_when_the_call_will_happen(run: Path, settings: Settings) -> None:
    assert lines(planning.plan_layers(run, settings)) == ["Première image"]
    recorded(run)
    assert lines(planning.plan_layers(run, settings)) == []
    assert lines(planning.plan_layers(run, settings, redraw=["lit:0", "scene:0"])) == ["Première image"]


def test_the_key_frame_estimate_adds_it_too(run: Path, settings: Settings) -> None:
    raw = script(run)
    raw["scenes"][0].pop("staging")
    (run / rs.SCRIPT).write_text(json.dumps(raw), encoding="utf-8")

    assert lines(planning.plan_stage(run, settings, "keyframes")) == ["Première image"]
    recorded(run)
    assert lines(planning.plan_stage(run, settings, "keyframes")) == []
    assert lines(planning.plan_run(run, settings, "regenerate", "visuals", [0])) == ["Première image"]


def test_the_judged_images_are_in_no_prompt() -> None:
    """A prompt that quotes a judged image would only learn it by heart."""
    judged = json.loads(Path("tests/fixtures/first_image_judgements.json").read_text(encoding="utf-8"))
    assert len(judged) == 12 and sum(verdict == "oui" for *_, verdict in judged) == 11
    prompts = " ".join(p.read_text(encoding="utf-8") for p in Path("prompts").glob("*.txt"))
    for sentence, image, _ in judged:
        assert image not in prompts and sentence.rstrip(".?") not in prompts


def test_reading_the_images_again_leaves_scene_one_to_its_own_plan(
    run: Path, settings: Settings, claude: Claude
) -> None:
    from video_pipeline.workflow.pictures import _held

    assert list(_held(run, settings, first_image.load_script(script(run)))) == [0]
    first_image.apply(run, settings, script(run), explicit=False)
    assert _held(run, settings, first_image.load_script(script(run))) == {}
