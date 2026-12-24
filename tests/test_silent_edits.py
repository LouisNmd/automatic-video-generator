"""Silent corrections (#302): the voice is kept when nothing that is heard changed."""

import json

import pytest

from video_pipeline.core.config import Settings
from video_pipeline.core.timeline import SceneTiming, Timeline, WordTiming
from video_pipeline.engines.voice.silent_edits import heard_texts, retext, silent_equivalent, why_not
from video_pipeline.engines.voice.silent_voice import keep_voice, voice_impact
from video_pipeline.engines.voice.voice_generator import VoiceGenerator


@pytest.mark.parametrize(
    "voiced, current",
    [
        ("Ils ont des ami partout.", "Ils ont des amis partout."),
        ("La ville est détruite", "la ville est détruite !"),
        ("L'eau des puit monte.", "L’eau des puits monte."),
        ("Les château tombent.", "Les châteaux tombent."),
        ("Une ami fidèle.", "Une amie fidèle."),
        ("Ils joue dehors.", "Ils jouent dehors."),
        ("Il va a Rome.", "Il va à Rome."),
    ],
)
def test_corrections_that_are_not_heard(voiced, current):
    assert silent_equivalent(voiced, current), why_not(voiced, current)


@pytest.mark.parametrize(
    "voiced, current",
    [
        ("les ami arrivent", "les amis arrivent"),  # liaison
        ("Il est mort ne.", "Il est mort né."),
        ("Un petit garçon", "Un petite garçon"),
        ("Il a 3 chats", "Il a 4 chats"),
        ("vingt ans", "vingts ans"),
        ("Voici Charle le roi", "Voici Charles le roi"),
        ("Le roi dort", "Le roi dort bien"),
        ("Un os blanc", "Un oss blanc"),
        ("[whispers] Viens", "[shouts] Viens"),
    ],
)
def test_corrections_that_may_be_heard(voiced, current):
    assert not silent_equivalent(voiced, current)


def test_the_heard_text_stands_only_for_the_accepted_correction():
    cached = {"scene_texts": ["des puit"], "accepted": {"0": "des puits"}}
    assert heard_texts(cached, ["des puits"]) == ["des puit"]
    assert heard_texts(cached, ["des puisatiers"]) == ["des puisatiers"]
    words = [WordTiming(text="des", start=0, end=1), WordTiming(text="puit", start=1, end=2)]
    assert [(w.text, w.end) for w in retext(words, "des puits")] == [("des", 1), ("puits", 2)]


def test_a_silent_correction_keeps_the_take_and_moves_the_captions(tmp_path):
    settings = Settings()
    before = {"scenes": [{"text": "Des puit partout."}]}
    after = {"scenes": [{"text": "Des puits partout."}]}
    generator = VoiceGenerator(settings.state_view())
    key = generator._take_key(generator.take_text(["Des puit partout."]))
    (tmp_path / "voice").mkdir()
    take = tmp_path / "voice" / "take.json"
    take.write_text(json.dumps({"key": key}), encoding="utf-8")
    words = [WordTiming(text=t, start=i, end=i + 1) for i, t in enumerate(["Des", "puit", "partout."])]
    scene = SceneTiming(index=0, text="Des puit partout.", audio_path="a", start=0, duration=3, words=words)
    Timeline(voice_engine="elevenlabs", scenes=[scene]).save(tmp_path / "timeline.json")

    impact = voice_impact(tmp_path, settings, before, after)
    assert impact is not None and impact.silent
    assert not keep_voice(tmp_path, settings, before, after, agreed=False)
    assert "accepted" not in json.loads(take.read_text())

    assert keep_voice(tmp_path, settings, before, after, agreed=True)
    cached = json.loads(take.read_text())
    assert cached["key"] == key and cached["accepted"] == {"0": "Des puits partout."}
    saved = Timeline.load(tmp_path / "timeline.json").scenes[0]
    assert [w.text for w in saved.words] == ["Des", "puits", "partout."] and saved.duration == 3
    # Back to what the take reads: the captions follow, nothing to tick.
    assert keep_voice(tmp_path, settings, after, before, agreed=False)
    assert Timeline.load(tmp_path / "timeline.json").scenes[0].text == "Des puit partout."

    louder = voice_impact(tmp_path, settings, before, {"scenes": [{"text": "Des tours partout."}]})
    assert louder is not None and not louder.silent and "$" in louder.message
