"""The intonation of a scene (#499). No network."""

from __future__ import annotations

from pathlib import Path

import pytest

from video_pipeline.core.delivery import limit_deliveries, scene_deliveries
from video_pipeline.core.script_models import Scene
from video_pipeline.engines.script.scene_structure import move_scene
from video_pipeline.engines.voice import voices
from video_pipeline.engines.voice.voice_generator import VoiceGenerator, compose_take, split_take
from video_pipeline.workflow.editing import only_deliveries

from .test_scene_structure import _raw
from .test_voice import CHAR, _alignment, _settings

DIRECTION = "[warm narration]"


def test_without_delivery_the_text_sent_and_its_key_do_not_change() -> None:
    texts = ["Un deux.", "Trois."]
    assert compose_take(texts, DIRECTION, deliveries=[None, None]) == compose_take(texts, DIRECTION)
    generator = VoiceGenerator(_settings().state_view())
    assert generator.take_text(texts, [None, None]) == generator.take_text(texts)


def test_the_general_direction_comes_back_after_a_played_scene_only() -> None:
    take = compose_take(["A.", "B.", "C."], DIRECTION, deliveries=["astonished", None, None])
    assert take.split("\n") == [f"{DIRECTION} [astonished] A.", f"{DIRECTION} B.", "C."]


def test_no_tag_reaches_the_words_of_the_timeline() -> None:
    texts = ["Le roi abdique.", "Son frère règne."]
    take = compose_take(texts, DIRECTION, deliveries=["tense", None])
    scenes = split_take(texts, _alignment(take), total=len(take) * CHAR, audio_path="t.mp3")
    assert [w.text for scene in scenes for w in scene.words] == ["Le", "roi", "abdique.", "Son", "frère", "règne."]
    assert scenes[0].words[0].start == pytest.approx(take.index("Le") * CHAR)


def test_a_model_without_tags_ignores_the_deliveries() -> None:
    settings = _settings()
    settings.voice.elevenlabs_model = "eleven_multilingual_v2"
    assert VoiceGenerator(settings.state_view()).take_text(["A."], ["somber"]) == "A."


def test_a_delivery_changes_the_take_and_reverting_it_brings_the_old_one_back() -> None:
    generator = VoiceGenerator(_settings().state_view())
    key = generator._take_key(generator.take_text(["A."]))
    assert not generator.take_matches(key, ["A."], None, ["somber"])
    assert generator.take_matches(key, ["A."], None, [None])


def test_a_proposal_is_brought_back_to_the_rules_and_an_unknown_value_is_neutral() -> None:
    beats = ["hook", "context", "stakes", "stakes", "turn", "turn", "turn", "turn", "turn", "payoff"]
    played = limit_deliveries(["awed"] * len(beats), beats)
    assert sum(1 for value in played if value) <= 6
    assert not any(all(played[i : i + 3]) for i in range(len(played) - 2))
    assert played[0] == "awed"
    assert scene_deliveries([{"delivery": "rire"}, {}, {"delivery": "somber"}]) == [None, None, "somber"]
    scene = {**_raw()["scenes"][0], "delivery": "rire"}
    assert Scene.model_validate(scene).delivery is None


def test_it_follows_a_moved_scene_and_alone_leaves_the_script_as_validated() -> None:
    raw = _raw()
    raw["scenes"][2]["delivery"] = "tense"
    moved, _ = move_scene(raw, 2, "down")
    assert scene_deliveries(moved["scenes"])[3] == "tense"
    plain = _raw()
    assert only_deliveries(plain, raw)
    raw["scenes"][0]["text"] = "Autre."
    assert not only_deliveries(plain, raw)


def test_a_sample_is_paid_once_per_sentence_and_intonation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def synthesize(self: VoiceGenerator, text: str, voice_id: str) -> tuple[bytes, None]:
        calls.append(text)
        return b"mp3", None

    monkeypatch.setattr(VoiceGenerator, "synthesize", synthesize)
    settings = _settings()
    first = voices.voice_sample(settings, "v", tmp_path, "Le roi dort.", "tense")
    assert voices.voice_sample(settings, "v", tmp_path, "Le roi dort.", "tense") == first
    assert len(calls) == 1 and "[quietly confident, building tension] Le roi dort." in calls[0]
    assert voices.voice_sample(settings, "v", tmp_path, "Le roi dort.") != first
    assert len(calls) == 2
