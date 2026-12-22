from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import pytest
import requests

from video_pipeline.config import Settings
from video_pipeline.publishing import PostContent
from video_pipeline.script_models import Script
from video_pipeline.visuals import CONTACT_SHEET, CREDITS, KeyframeGenerator, load_script
from video_pipeline.visuals.ai_image import GeminiImageGenerator
from video_pipeline.visuals.models import MANUAL
from video_pipeline.visuals.prompts import character_prompt, keyframe_prompt, scene_cast

from .conftest import make_tone, requires_ffmpeg

EXAMPLE: dict[str, Any] = json.loads(Path("examples/script_example.json").read_text(encoding="utf-8"))


def _example() -> dict[str, Any]:
    """The example script as a script without staging: every scene gets a key frame (the pre-2D-engine format)."""
    script = json.loads(json.dumps(EXAMPLE))
    for scene in script["scenes"]:
        scene.pop("staging", None)
    return script


#: The example's object scenes: since #279 no plan type draws them, so they keep a key frame.
OBJECT_SCENES = [5, 12]


def _staged() -> dict[str, Any]:
    """The example script as it is: every scene has a staging, so the 2D engine draws it (#271).

    Except the two object scenes (5 and 12): the gesture plan is gone (#279), they are fixed images with a key frame.
    """
    return json.loads(json.dumps(EXAMPLE))


def _scenes_with(script: dict[str, Any], character: str) -> list[int]:
    return [i for i, scene in enumerate(script["scenes"]) if character in scene["shot"]["characters"]]


# ------------------------------------------------------------------ prompts


def test_prompts_carry_the_style_the_look_and_no_text() -> None:
    script = Script.model_validate(EXAMPLE)
    style = Settings().visuals.style
    edward = script.cast[0]
    prompt = character_prompt(style, script, edward)
    assert prompt.startswith(style)
    assert edward.look in prompt and script.setting in prompt and "Cold palette" in prompt
    assert "caricature" in prompt and "not realistic portraits" in prompt
    assert "No text" in prompt

    scene = script.scenes[6]  # Baldwin and Edward, in the order of the cast
    assert [c.id for c in scene_cast(script, scene)] == ["edward", "baldwin"]
    frame = keyframe_prompt(style, script, scene)
    assert "Reference image 1 shows Edward VIII" in frame and "Reference image 2 shows Stanley Baldwin" in frame
    assert "Edward VIII and Stanley Baldwin are drawn as stylised cartoon caricatures" in frame
    assert scene.shot.action.rstrip(".") in frame and scene.shot.light in frame

    empty = keyframe_prompt(style, script, script.scenes[5])  # no character: no reference sentence
    assert "Reference image" not in empty and "caricature" not in empty


# ------------------------------------------------------------------- gemini


class FakeResponse:
    def __init__(self, status: int, payload: dict[str, Any]) -> None:
        self.status_code = status
        self.payload = payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}", response=self)  # type: ignore[arg-type]

    def json(self) -> dict[str, Any]:
        return self.payload


def _image_answer(data: bytes = b"png") -> dict[str, Any]:
    encoded = base64.b64encode(data).decode()
    return {"candidates": [{"content": {"parts": [{"inlineData": {"mimeType": "image/png", "data": encoded}}]}}]}


def test_gemini_sends_references_before_the_prompt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[dict[str, Any]] = []

    def fake_post(url: str, headers: dict[str, str], json: dict[str, Any], timeout: int) -> FakeResponse:
        sent.append({"url": url, "headers": headers, "json": json})
        return FakeResponse(200, _image_answer(b"drawn"))

    monkeypatch.setattr(requests, "post", fake_post)
    settings = Settings()
    settings.gemini_api_key = "k"
    ref = tmp_path / "edward.png"
    ref.write_bytes(b"ref")
    target = GeminiImageGenerator(settings).generate("a prompt", tmp_path / "out" / "scene.png", [ref])
    assert target.read_bytes() == b"drawn"
    body = sent[0]["json"]
    parts = body["contents"][0]["parts"]
    assert parts[0]["inline_data"] == {"mime_type": "image/png", "data": base64.b64encode(b"ref").decode()}
    assert parts[1]["text"].startswith("a prompt\nAnatomy: ")  # the rules added when sending (#268, #274)
    assert body["generationConfig"]["imageConfig"] == {"aspectRatio": "9:16", "imageSize": "1K"}
    assert "gemini-3.1-flash-image:generateContent" in sent[0]["url"]
    assert sent[0]["headers"]["x-goog-api-key"] == "k"


def test_gemini_refusals_are_not_retried_and_key_is_required(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    def refused(*_: Any, **__: Any) -> FakeResponse:
        calls.append(1)
        return FakeResponse(400, {})

    monkeypatch.setattr(requests, "post", refused)
    settings = Settings()
    settings.gemini_api_key = "k"
    with pytest.raises(requests.HTTPError):
        GeminiImageGenerator(settings).generate("p", tmp_path / "x.png")
    assert len(calls) == 1
    with pytest.raises(ValueError, match="SAFETY"):
        GeminiImageGenerator.image_bytes({"candidates": [{"finishReason": "SAFETY", "content": {"parts": []}}]})
    settings.gemini_api_key = ""
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        GeminiImageGenerator(settings).generate("p", tmp_path / "x.png")


# ---------------------------------------------------------------- generator


class FakeAI(GeminiImageGenerator):
    """Writes a different file at every call and records what was asked."""

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self.calls: list[tuple[str, str, list[str]]] = []
        self.fail: set[str] = set()

    @property
    def available(self) -> bool:
        return True

    def generate(
        self, prompt: str, target: Path, references: list[Path] | None = None, scene_rules: bool = True
    ) -> Path:
        name = target.name.replace(".new.png", "")
        if name in self.fail:
            raise ValueError("refusé")
        self.calls.append((name, prompt, [r.name for r in references or []]))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(f"{name}-{len(self.calls)}".encode())
        return target

    def names(self, start: int = 0) -> list[str]:
        return sorted(call[0] for call in self.calls[start:])


@pytest.fixture
def generator() -> tuple[KeyframeGenerator, FakeAI]:
    settings = Settings()
    ai = FakeAI(settings)
    return KeyframeGenerator(settings, ai=ai), ai


def test_cast_first_then_every_scene_with_its_references(
    tmp_path: Path, generator: tuple[KeyframeGenerator, FakeAI]
) -> None:
    gen, ai = generator
    script = _example()
    frames = gen.generate(script, tmp_path / "visuals")
    count = len(script["scenes"])
    assert [f.name for f in frames] == [f"scene_{i:02d}.png" for i in range(count)]
    cast_calls = [c for c in ai.calls if not c[0].startswith("scene_")]
    assert sorted(c[0] for c in cast_calls) == ["baldwin", "edward", "elizabeth", "wallis"]
    by_name = {c[0]: c[2] for c in ai.calls}
    assert by_name["scene_06"] == ["edward.png", "baldwin.png"]
    assert by_name["scene_05"] == []
    assert (tmp_path / "visuals" / "cast" / "edward.png").exists()
    sheet = (tmp_path / "visuals" / CONTACT_SHEET).read_text(encoding="utf-8")
    assert "Stanley Baldwin" in sheet and "Prompt envoyé" in sheet and "regenerate" in sheet
    assert "générées par IA" in (tmp_path / CREDITS).read_text(encoding="utf-8")

    # Nothing changed: nothing is drawn again.
    before = len(ai.calls)
    gen.generate(script, tmp_path / "visuals")
    assert len(ai.calls) == before


def test_only_what_changed_is_drawn_again(tmp_path: Path, generator: tuple[KeyframeGenerator, FakeAI]) -> None:
    gen, ai = generator
    script = _example()
    out = tmp_path / "visuals"
    gen.generate(script, out)

    start = len(ai.calls)
    script["scenes"][3]["shot"]["action"] = "Close-up: Wallis lights a cigarette and smiles"
    script["scenes"][4]["text"] = "Le texte change, pas le plan."
    gen.generate(script, out)
    assert ai.names(start) == ["scene_03"]

    start = len(ai.calls)
    script["cast"][2]["look"] += ", round glasses"
    gen.generate(script, out)
    assert ai.names(start) == sorted(["baldwin"] + [f"scene_{i:02d}" for i in _scenes_with(script, "baldwin")])

    start = len(ai.calls)
    gen.generate(script, out, force={0})
    assert ai.names(start) == ["scene_00"]


def test_images_dropped_by_hand_are_kept_and_used(tmp_path: Path, generator: tuple[KeyframeGenerator, FakeAI]) -> None:
    gen, ai = generator
    script = _example()
    out = tmp_path / "visuals"
    gen.generate(script, out)

    (out / "scene_02.png").unlink()
    (out / "scene_02.jpg").write_bytes(b"my own frame")
    (out / "cast" / "wallis.png").write_bytes(b"my own wallis")
    start = len(ai.calls)
    frames = gen.generate(script, out)
    # Wallis is not redrawn, but her shots are, from the new reference; scene 2 stays the user's.
    assert ai.names(start) == [f"scene_{i:02d}" for i in _scenes_with(script, "wallis")]
    assert frames[2].name == "scene_02.jpg"
    index = gen.load_index(out)
    assert index.scenes["2"].kind == MANUAL and index.cast["wallis"].kind == MANUAL

    # A manual image is kept on later runs too, unless the scene is forced.
    start = len(ai.calls)
    gen.generate(script, out)
    assert ai.names(start) == []
    gen.generate(script, out, force={2})
    assert ai.names(start) == ["scene_02"]
    assert not (out / "scene_02.jpg").exists()

    # Deleting a character's image redraws it, then every shot where it appears.
    start = len(ai.calls)
    (out / "cast" / "elizabeth.png").unlink()
    gen.generate(script, out)
    assert ai.names(start) == sorted(["elizabeth"] + [f"scene_{i:02d}" for i in _scenes_with(script, "elizabeth")])


def test_failures_are_reported_and_the_rest_is_kept(
    tmp_path: Path, generator: tuple[KeyframeGenerator, FakeAI]
) -> None:
    gen, ai = generator
    script = _example()
    out = tmp_path / "visuals"
    ai.fail = {"scene_04", "wallis"}
    with pytest.raises(RuntimeError, match="scène 4") as error:
        gen.generate(script, out)
    assert "personnage wallis" in str(error.value)
    assert "image de référence manquante : wallis" in str(error.value)
    assert (out / "scene_00.png").exists() and not (out / "scene_04.png").exists()

    ai.fail = set()
    start = len(ai.calls)
    gen.generate(script, out)
    assert ai.names(start) == sorted(
        ["scene_04", "wallis"] + [f"scene_{i:02d}" for i in _scenes_with(script, "wallis")]
    )


def test_scripts_of_the_archive_format_are_refused_and_old_images_set_aside(
    tmp_path: Path, generator: tuple[KeyframeGenerator, FakeAI]
) -> None:
    gen, _ = generator
    old_script = {"title": "t", "hook": "h", "scenes": [{"text": "a", "visual": {"description": "crown"}}]}
    with pytest.raises(ValueError, match="regenerate"):
        load_script(old_script)

    out = tmp_path / "visuals"
    out.mkdir()
    (out / "index.json").write_text(json.dumps({"0": {"query": "q", "file": "scene_00.jpg"}}), encoding="utf-8")
    (out / "scene_00.jpg").write_bytes(b"archive photo")
    (out / "candidates").mkdir()
    gen.generate(_example(), out)
    assert (out / "archives" / "scene_00.jpg").read_bytes() == b"archive photo"
    assert (out / "archives" / "candidates").is_dir()
    assert gen.load_index(out).scenes["0"].kind != MANUAL


@requires_ffmpeg
def test_caption_says_the_illustrations_are_generated(
    tmp_path: Path, generator: tuple[KeyframeGenerator, FakeAI]
) -> None:
    gen, _ = generator
    script = _example()
    (tmp_path / "script.json").write_text(json.dumps(script), encoding="utf-8")
    gen.generate(script, tmp_path / "visuals")
    make_tone(tmp_path / "final.mp4", 1.0)
    content = PostContent.from_run(tmp_path)
    assert content.ai_images and content.credits == []
    assert "Illustrations générées par IA." in content.caption


# ------------------------------------------------- no key frame for 2D scenes (#271)


def test_a_2d_scene_gets_no_key_frame_but_its_cast_is_drawn(
    tmp_path: Path, generator: tuple[KeyframeGenerator, FakeAI]
) -> None:
    gen, ai = generator
    script = _staged()
    frames = gen.generate(script, tmp_path / "visuals")
    assert [i for i, f in enumerate(frames) if f is not None] == OBJECT_SCENES
    assert sorted(c[0] for c in ai.calls if c[0].startswith("scene_")) == ["scene_05", "scene_12"]
    assert sorted(c[0] for c in ai.calls if not c[0].startswith("scene_")) == [
        "baldwin",
        "edward",
        "elizabeth",
        "wallis",
    ]
    assert gen.plan(script, tmp_path / "visuals") == ([], [])


def test_a_scene_taken_out_of_the_engine_draws_its_key_frame(
    tmp_path: Path, generator: tuple[KeyframeGenerator, FakeAI]
) -> None:
    from video_pipeline.scene2d_choices import Choices, SceneChoice, save_choices

    gen, ai = generator
    script = _staged()
    out = tmp_path / "visuals"
    save_choices(out, Choices(scenes={"2": SceneChoice(mode="still")}))
    frames = gen.generate(script, out)
    assert [i for i, f in enumerate(frames) if f is not None] == [2, *OBJECT_SCENES]
    assert [c for c in ai.names() if c.startswith("scene_")] == ["scene_02", "scene_05", "scene_12"]


def test_force_draws_a_2d_scene_and_an_existing_key_frame_is_kept(
    tmp_path: Path, generator: tuple[KeyframeGenerator, FakeAI]
) -> None:
    gen, ai = generator
    script = _staged()
    out = tmp_path / "visuals"
    gen.generate(script, out)
    start = len(ai.calls)
    frames = gen.generate(script, out, force={4})
    assert ai.names(start) == ["scene_04"]
    assert frames[4] is not None and frames[3] is None
    start = len(ai.calls)
    first = frames[4].read_bytes()
    gen.generate(script, out)  # nothing forced: the existing key frame stays as it is, nothing is drawn
    assert len(ai.calls) == start
    assert frames[4].read_bytes() == first


def test_resolved_mode_follows_the_choice_then_the_staging() -> None:
    from video_pipeline.scene2d_choices import SceneChoice, resolved_mode

    script = Script.model_validate(EXAMPLE)
    assert resolved_mode(script.scenes[0]) == "2d"
    assert resolved_mode(script.scenes[0], SceneChoice(mode="clip")) == "clip"
    assert resolved_mode({"text": "x"}) == "still"
    assert resolved_mode({"staging": {"subject": "person"}}) == "2d"
