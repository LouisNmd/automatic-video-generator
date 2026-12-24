"""The texts of a scene's drawing (#391): what is listed is what is sent, and nothing changes without « Accepter »."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from video_pipeline.app.cli import build_parser, run_command
from video_pipeline.connectors.translation import _Text, _Texts
from video_pipeline.core.config import Settings
from video_pipeline.core.scene2d_choices import SceneChoice
from video_pipeline.core.script_models import Character, Scene, Script, Shot, Staging
from video_pipeline.engines.images import image_texts
from video_pipeline.engines.images.image_rewriter import ImageRewriter, _Answer, _Rewritten
from video_pipeline.workflow.editing import ScenePatch, ScriptPatch, apply_patch

FRAME, WRITTEN, DECOR, OBJECT = "FRAMEMARK a desk", "WRITTENMARK a boat", "DECORMARK a room", "OBJECTMARK a key"
MARKS = {"frame": "FRAMEMARK", "image_prompt": "WRITTENMARK", "decor": "DECORMARK", "object": "OBJECTMARK"}


def _script(written: str | None = None, characters: tuple[str, ...] = ("ada",)) -> Script:
    scene = Scene(
        text="Une phrase.",
        beat="hook",
        claims=[],
        shot=Shot(frame=FRAME, camera="static", characters=list(characters), light="light from the left"),
        staging=Staging(subject="character", action="none", framing="medium", decor=DECOR, object=OBJECT),
        image_prompt=written,
    )
    cast = [
        Character(id="ada", name="Ada", real_person=False, look="a red coat"),
        Character(id="bob", name="Bob", real_person=False, look="a hat"),
    ]
    return Script.model_construct(
        title="t", setting="London", palette="warm", cast=cast, scenes=[scene, scene.model_copy()]
    )


def _plan(tmp_path: Path, script: Script, recipe: str | None, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr(image_texts, "recipe_of", lambda *a: recipe)
    return image_texts.drawing(Settings(), tmp_path, script, 0)


@pytest.mark.parametrize(
    ("recipe", "written", "expected"),
    [
        (None, None, ["frame"]),
        (None, WRITTEN, ["image_prompt"]),
        ("living_scene", None, ["frame", "decor"]),
        ("lit_character", WRITTEN, ["image_prompt", "decor"]),
        ("living_set", None, ["frame", "decor"]),
        ("lit_object", None, ["frame", "object", "decor"]),
    ],
)
def test_the_fields_listed_are_the_texts_sent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, recipe: str | None, written: str | None, expected: list[str]
) -> None:
    plan = _plan(tmp_path, _script(written), recipe, monkeypatch)
    assert [f.id for f in plan.fields] == expected
    for name, mark in MARKS.items():
        assert (mark in plan.prompt) == (name in expected), name
    assert plan.characters == ("draw them with exactly" in plan.prompt)


def test_the_decor_changes_what_is_drawn(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    script = _script()
    before = _plan(tmp_path, script, "living_set", monkeypatch)
    raw = {"scenes": [{"text": "x", "staging": {"decor": DECOR}}]}
    patched = apply_patch(raw, ScriptPatch(scenes=[ScenePatch(index=0, decor=" a harbour ")]))
    assert patched["scenes"][0]["staging"]["decor"] == "a harbour" and raw["scenes"][0]["staging"]["decor"] == DECOR
    script.scenes[0].staging = script.scenes[0].staging.model_copy(update={"decor": "a harbour"})
    after = image_texts.drawing(Settings(), tmp_path, script, 0)
    assert after.prompt != before.prompt and after.fingerprint != before.fingerprint
    with pytest.raises(ValueError, match="ne peut pas être vide"):
        apply_patch(raw, ScriptPatch(scenes=[ScenePatch(index=0, decor=" ")]))
    with pytest.raises(ValueError, match="pas de mise en scène"):
        apply_patch({"scenes": [{"text": "x"}]}, ScriptPatch(scenes=[ScenePatch(index=0, object="a")]))


def test_the_plan_of_a_scene_follows_the_choice(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    script = _script()
    assert image_texts.recipe_of(tmp_path, script, 0) == "lit_character"
    monkeypatch.setattr(image_texts, "choice_of", lambda *a: SceneChoice(mode="still"))
    assert image_texts.recipe_of(tmp_path, script, 0) is None


class _LLM:
    def __init__(self, *answers: Any) -> None:
        self.answers, self.calls = list(answers), []

    def parse(self, system: str, user: str, schema: type, **kwargs: Any) -> Any:
        self.calls.append((system, user, kwargs))
        return self.answers.pop(0)


def _answer(**english: str) -> _Answer:
    return _Answer(
        fields=[_Rewritten(id=k, english=v, french=f"fr {v}", old_french=f"ancien {k}") for k, v in english.items()]
    )


def test_a_rewrite_only_proposes_what_changes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    script = _script()
    plan = _plan(tmp_path, script, "living_scene", monkeypatch)
    llm = _LLM(_answer(frame=FRAME, decor="a dark room"))
    proposal = ImageRewriter(Settings(), llm).rewrite(tmp_path, script, 0, plan, "plus sombre")  # type: ignore[arg-type]
    assert [(f.id, f.after, f.after_fr) for f in proposal.fields] == [("decor", "a dark room", "fr a dark room")]
    assert proposal.fingerprint == plan.fingerprint and "plus sombre" in llm.calls[0][1]


@pytest.mark.parametrize(
    "bad",
    [
        _answer(style="oil"),
        _answer(frame=""),
        _answer(frame="Bob at a desk"),
    ],
    ids=["unknown field", "empty", "character not ticked"],
)
def test_two_bad_answers_refuse_and_store_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad: _Answer
) -> None:
    script = _script()
    plan = _plan(tmp_path, script, None, monkeypatch)
    llm = _LLM(bad, bad)
    with pytest.raises(RuntimeError, match="Rien n'a été enregistré"):
        ImageRewriter(Settings(), llm).rewrite(tmp_path, script, 0, plan, "change")  # type: ignore[arg-type]
    assert len(llm.calls) == 2 and not list(tmp_path.iterdir())


def test_an_impossible_request_is_said_at_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    script = _script()
    plan = _plan(tmp_path, script, "living_set", monkeypatch)
    llm = _LLM(_Answer(fields=[], impossible="Ce plan ne montre personne."))
    with pytest.raises(RuntimeError, match="ne montre personne"):
        ImageRewriter(Settings(), llm).rewrite(tmp_path, script, 0, plan, "ajoute Ada")  # type: ignore[arg-type]
    assert len(llm.calls) == 1


def test_french_is_asked_once_and_forgotten_when_the_english_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan = _plan(tmp_path, _script(), "living_set", monkeypatch)
    llm = _LLM(_Texts(fields=[_Text(id="frame", text="un bureau"), _Text(id="decor", text="une pièce")]))
    writer = ImageRewriter(Settings(), llm)  # type: ignore[arg-type]
    assert writer.to_french(tmp_path, plan) == 2
    assert writer.to_french(tmp_path, plan) == 0 and len(llm.calls) == 1
    assert llm.calls[0][2]["model"] == "claude-haiku-5-5"
    assert image_texts.french_of(tmp_path, DECOR) == "une pièce"
    assert image_texts.french_of(tmp_path, DECOR + " at night") is None


def test_an_edited_french_text_becomes_a_proposal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    plan = _plan(tmp_path, _script(), "living_set", monkeypatch)
    image_texts.keep_french(tmp_path, {DECOR: "une pièce"})
    writer = ImageRewriter(Settings(), _LLM(_Texts(fields=[_Text(id="decor", text="a cellar")])))  # type: ignore[arg-type]
    proposal = writer.from_french(tmp_path, plan, {"decor": "une cave"})
    assert [(f.before_fr, f.after_fr, f.after) for f in proposal.fields] == [("une pièce", "une cave", "a cellar")]
    with pytest.raises(ValueError, match="n'envoie pas"):
        writer.from_french(tmp_path, plan, {"object": "une clé"})
    image_texts.save_proposal(tmp_path, 3, proposal)
    assert image_texts.proposal_of(tmp_path, 3) == proposal and image_texts.proposal_of(tmp_path, 0) is None
    image_texts.save_proposal(tmp_path, 3, None)
    assert image_texts.proposal_of(tmp_path, 3) is None


def test_the_command_line_only_proposes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    example = Path(__file__).parent.parent / "examples" / "script_example.json"
    run = tmp_path / "output" / "20261201_100000_roi"
    run.mkdir(parents=True)
    (run / "script.json").write_text(example.read_text(encoding="utf-8"), encoding="utf-8")
    (run / "manifest.json").write_text('{"topic": "roi"}', encoding="utf-8")
    llm = _LLM(_answer(decor="a cellar"))
    monkeypatch.setattr("video_pipeline.engines.images.image_rewriter.LLMClient", lambda *_a: llm)
    args = build_parser().parse_args(["regenerate", str(run), "image-text", "--scene", "0", "--hint", "une cave"])

    answer = run_command(args, Settings())

    assert answer["proposal"]["instructions"] == "une cave"
    assert image_texts.proposal_of(run, 0) is not None
    assert (run / "script.json").read_text(encoding="utf-8") == example.read_text(encoding="utf-8")
