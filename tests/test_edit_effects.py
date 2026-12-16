"""The punchy edit (ticket #82): punch-in, camera moves, key words, flash, sound design, ducking.

The rule that matters: **no effect moves an image against the voice**. Every effect lives inside its scene or on the
audio, so the total duration and the instant of every cut are the same with and without effects.
"""

from __future__ import annotations

import array
import subprocess
from pathlib import Path
from typing import Any

import pytest

from video_pipeline.assembler import Assembler
from video_pipeline.captions import build_ass
from video_pipeline.config import Settings
from video_pipeline.effects import (
    AssemblyOptions,
    Effects,
    SceneEffects,
    build_effects,
    emphasis_problem,
    find_emphasis,
    key_words,
    normalize,
)
from video_pipeline.timeline import SceneTiming, Timeline, WordTiming
from video_pipeline.utils import probe_duration

from .conftest import make_color_image, requires_ffmpeg

FPS = 30
COLORS = ["red", "blue", "green", "yellow", "magenta"]
DURATIONS = [1.0, 1.2, 1.1, 1.3, 1.0]


def _timeline(durations: list[float] = DURATIONS) -> Timeline:
    """One scene per duration, each « un deux trois » spoken in its first second."""
    scenes: list[SceneTiming] = []
    start = 0.0
    for index, duration in enumerate(durations):
        words = [
            WordTiming(text=text, start=start + 0.1 + 0.2 * n, end=start + 0.25 + 0.2 * n)
            for n, text in enumerate(["Un,", "soudain", "trois."])
        ]
        scenes.append(
            SceneTiming(
                index=index, text="Un, soudain trois.", audio_path="", start=start, duration=duration, words=words
            )
        )
        start += duration
    return Timeline(voice_engine="test", scenes=scenes)


def _scenes(emphasis: dict[int, str] | None = None, turn: int = 3) -> list[dict[str, Any]]:
    emphasis = emphasis or {}
    return [
        {"text": "Un, soudain trois.", "beat": "turn" if i == turn else "context", "emphasis": emphasis.get(i)}
        for i in range(len(DURATIONS))
    ]


def _settings(**off: bool) -> Settings:
    """Settings with every effect on, except the ones switched off by name (``punch=False``…)."""
    settings = Settings()
    settings.assembler.resolution = "270x480"  # same 9:16 ratio, 16 times fewer pixels (#214)
    settings.assembler.ken_burns = False
    settings.assembler.punch_in.enabled = off.get("punch", True)
    settings.assembler.impact.enabled = off.get("impact", True)
    settings.assembler.sfx.enabled = off.get("sfx", True)
    settings.assembler.ducking.enabled = off.get("ducking", True)
    return settings


# ------------------------------------------------------------------ words and key words


def test_words_are_compared_without_case_accents_or_punctuation() -> None:
    assert normalize("Soudain,") == normalize("SOUDAIN") == "soudain"
    assert normalize("Élève !") == "eleve"
    words = [WordTiming(text=t, start=i, end=i + 0.5) for i, t in enumerate(["Il", "était", "Soudain,", "là"])]
    assert find_emphasis(words, "soudain") == 2
    assert find_emphasis(words, "etait soudain") == 1
    assert find_emphasis(words, "demain") is None
    assert find_emphasis(words, "  ") is None


def test_a_key_word_must_be_in_the_text_and_short() -> None:
    assert emphasis_problem("Il perd tout, soudain.", "soudain") is None
    assert emphasis_problem("Il perd tout, soudain.", "") is None
    assert "n'est pas dans le texte" in (emphasis_problem("Il perd tout.", "soudain") or "")
    assert "3 au plus" in (emphasis_problem("a b c d", "a b c d") or "")


# ------------------------------------------------------------------ the plan of the effects


def test_an_impact_is_placed_at_the_start_of_the_key_word() -> None:
    effects = build_effects(_settings(), _timeline(), _scenes({2: "soudain"}))
    start = sum(DURATIONS[:2])
    expected = round((start + 0.1 + 0.2 - start) * FPS)
    assert effects.scenes[2].impact_frame == expected
    assert [e.impact_frame for i, e in enumerate(effects.scenes) if i != 2] == [None] * 4
    impacts = [s for s in effects.sounds if s.kind == "impact"]
    assert [round(s.start, 3) for s in impacts] == [round(start + 0.3, 3)]


def test_never_more_than_three_flashes_in_any_second() -> None:
    from video_pipeline.effects import limit_flashes, scene_starts

    starts = scene_starts([0.3] * 10)
    kept, warnings = limit_flashes(list(range(10)), starts)
    for first in kept:
        assert len([i for i in kept if 0 <= starts[i] - starts[first] <= 1.0]) <= 3
    assert kept[:3] == [0, 1, 2], "the first flashes of a window are the ones kept"
    assert len(warnings) == 1 and "pas plus de 3 flashs par seconde" in warnings[0]
    assert "scènes 4" in warnings[0] or "scène 4" in warnings[0]


def test_the_normal_flash_choice_is_left_alone() -> None:
    from video_pipeline.effects import limit_flashes, scene_starts

    starts = scene_starts([3.0, 3.0, 3.0, 3.0])
    assert limit_flashes([3, 1, 99, -1], starts) == ([1, 3], [])
    assert limit_flashes([], starts) == ([], [])


def test_removed_flashes_change_neither_the_cuts_nor_the_duration() -> None:
    timeline = _timeline([0.3] * 8)
    settings = _settings()
    settings.assembler.sfx.max_per_video = 99  # the cap of sounds (#112) is not under test here
    crowded = build_effects(settings, timeline, _scenes(), AssemblyOptions(flash_scenes=list(range(1, 8))))
    plain = build_effects(settings, timeline, _scenes(), AssemblyOptions())
    assert len(crowded.scenes) == len(plain.scenes) == 8
    starts = [i * 0.3 for i in range(8)]
    on = [starts[i] for i, e in enumerate(crowded.scenes) if e.flash]
    assert on[:3] == starts[1:4] and len(on) < 7  # scene 0 never takes a flash (#110)
    assert all(len([x for x in on if 0 <= x - first <= 1.0]) <= 3 for first in on)
    assert any("flash retiré" in w for w in crowded.warnings)
    assert [s.start for s in crowded.sounds if s.kind == "whoosh"] == [
        s.start for s in plain.sounds if s.kind == "whoosh"
    ]


def test_a_missing_key_word_gives_no_impact_and_a_warning() -> None:
    effects = build_effects(_settings(), _timeline(), _scenes({1: "introuvable"}))
    assert effects.scenes[1].impact_frame is None
    assert effects.warnings == ["scène 2 : mot clé « introuvable » introuvable dans le texte lu"]
    assert not [s for s in effects.sounds if s.kind == "impact"]
    assert key_words(_scenes({1: "introuvable"}), _timeline())[1] == effects.warnings


def test_whooshes_are_centred_on_the_cuts_and_never_before_the_first_scene() -> None:
    settings = _settings()
    settings.assembler.sfx.whoosh_on = "all"  # the default is « beats » since #158
    effects = build_effects(settings, _timeline(), _scenes())
    whooshes = [s.start for s in effects.sounds if s.kind == "whoosh"]
    cuts = [sum(DURATIONS[:i]) for i in range(1, len(DURATIONS))]
    assert whooshes == pytest.approx([c - 0.25 for c in cuts])


def test_the_riser_ends_on_the_first_turn_and_is_shortened_when_the_scene_before_is_short() -> None:
    settings = _settings()
    riser = next(s for s in build_effects(settings, _timeline(), _scenes(turn=3)).sounds if s.kind == "riser")
    assert riser.length == pytest.approx(1.1) and riser.start + riser.length == pytest.approx(sum(DURATIONS[:3]))
    longer = _timeline([2.0, 2.0, 2.0, 2.0, 2.0])
    riser = next(s for s in build_effects(settings, longer, _scenes(turn=3)).sounds if s.kind == "riser")
    assert riser.length == pytest.approx(1.5) and riser.start == pytest.approx(6.0 - 1.5)


def test_flash_scenes_and_sound_design_follow_the_run_options() -> None:
    options = AssemblyOptions(flash_scenes=[2, 99])
    effects = build_effects(_settings(), _timeline(), _scenes(), options)
    assert [e.flash for e in effects.scenes] == [False, False, True, False, False]
    assert any(s.kind == "impact" and s.start == pytest.approx(sum(DURATIONS[:2])) for s in effects.sounds)
    muted = build_effects(_settings(), _timeline(), _scenes(), AssemblyOptions(flash_scenes=[2], sfx=False))
    assert muted.sounds == [] and muted.scenes[2].flash
    forced = build_effects(_settings(sfx=False), _timeline(), _scenes(), AssemblyOptions(sfx=True))
    assert forced.sounds, "the run's choice wins over the global setting"
    assert build_effects(_settings(sfx=False), _timeline(), _scenes()).sounds == []


def test_assembly_options_are_tolerant(tmp_path: Path) -> None:
    assert AssemblyOptions.load(tmp_path) == AssemblyOptions()
    (tmp_path / "assembly.json").write_text("{not json", encoding="utf-8")
    assert AssemblyOptions.load(tmp_path) == AssemblyOptions()
    AssemblyOptions(flash_scenes=[3], sfx=False).save(tmp_path)
    assert AssemblyOptions.load(tmp_path) == AssemblyOptions(flash_scenes=[3], sfx=False)


# ------------------------------------------------------------------ the command


def _graph(settings: Settings, effects: Effects | None = None, music: bool = False, tmp: Path = Path("/tmp")) -> str:
    music_path = None
    if music:
        music_path = tmp / "music.mp3"
        music_path.write_bytes(b"")
    cmd = Assembler(settings).build_command(
        [tmp / f"{i}.png" for i in range(len(DURATIONS))],
        DURATIONS,
        tmp / "voice.mp3",
        tmp / "c.ass",
        tmp / "out.mp4",
        music_path,
        effects=effects,
    )
    return cmd[cmd.index("-filter_complex") + 1]


def test_no_punch_in_on_the_first_scene_but_on_every_other_one() -> None:
    chains = _graph(_settings()).split(";")
    assert "crop=w=iw/" not in chains[0], "the hook starts on a sharp, normal framing"
    assert all("crop=w=iw/1.08000" in chain for chain in chains[1:5]), "a tighter framing from the cut on"


def test_punch_in_can_be_switched_off() -> None:
    graph = _graph(_settings(punch=False))
    assert "zoompan" not in graph and "crop=w=iw/" not in graph


def test_the_camera_moves_follow_a_fixed_sequence_and_are_deterministic() -> None:
    settings = Settings()
    settings.assembler.punch_in.enabled = False
    assembler = Assembler(settings)
    chains = [assembler._scene_filter(i, 3.0) for i in range(5)]
    assert chains == [assembler._scene_filter(i, 3.0) for i in range(5)]
    assert "x='iw/2-(iw/zoom/2)'" in chains[0] and "x='iw/2-(iw/zoom/2)'" in chains[1], "in and out stay centred"
    assert "x='iw*" in chains[2] and "x='iw*" in chains[3] and chains[2] != chains[3], "left and right pan"
    assert chains[4] == chains[0], "the sequence starts again"
    assert [assembler._camera(i, 3.0, None, True).move for i in range(5)] == ["in", "out", "left", "right", "in"]
    settings.assembler.ken_burns_moves = ["out"]
    assert Assembler(settings)._camera(0, 3.0, None, True).move == "out"


def test_the_impact_is_a_push_that_starts_at_the_frame_of_the_key_word() -> None:
    effects = Effects(scenes=[SceneEffects(), SceneEffects(impact_frame=8, flash=True)])
    assembler = Assembler(_settings())
    chain = assembler._scene_filter(1, 1.0, effects.scenes[1])
    assert "(on-8)/" in chain and chain.count("zoompan") == 1
    assert chain.count("fade=type=in:start_frame=0:nb_frames=4:color=white") == 1
    assert "(on-" not in assembler._scene_filter(1, 1.0, SceneEffects())
    assert "(on-" not in Assembler(_settings(impact=False))._scene_filter(1, 1.0, effects.scenes[1])


def test_a_clip_gets_the_framing_after_fitting_and_a_push_on_a_big_canvas() -> None:
    chain = Assembler(Settings())._clip_filter(1.0, 1.0, 2, SceneEffects(flash=True))
    assert chain.index("trim=duration") < chain.index("crop=w=iw/1.08000") < chain.index("fade=type=in")
    assert "zoompan" not in chain, "a fixed framing is a plain crop: nothing moves, nothing shakes"
    pushed = Assembler(Settings())._clip_filter(1.0, 1.0, 2, SceneEffects(impact_frame=10))
    assert pushed.count("zoompan") == 1 and "scale=2160:3840" in pushed
    assert "zoompan" not in Assembler(Settings())._clip_filter(1.0, 1.0, 0)


def test_ducking_only_exists_with_music(tmp_path: Path) -> None:
    assert "sidechaincompress" not in _graph(_settings(), tmp=tmp_path)
    with_music = _graph(_settings(), music=True, tmp=tmp_path)
    assert "sidechaincompress=threshold=0.05:ratio=8.0" in with_music and "asplit=2[voice][voice_key]" in with_music
    assert "sidechaincompress" not in _graph(_settings(ducking=False), music=True, tmp=tmp_path)


def test_sounds_are_added_to_the_same_command() -> None:
    settings = _settings()
    effects = build_effects(settings, _timeline(), _scenes({2: "soudain"}), AssemblyOptions(flash_scenes=[1]))
    cmd = Assembler(settings).build_command(
        [Path(f"{i}.png") for i in range(5)],
        DURATIONS,
        Path("v.mp3"),
        Path("c.ass"),
        Path("o.mp4"),
        effects=effects,
    )
    assert sum(1 for part in cmd if part.endswith("synth_01.wav")) == 3
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert graph.count("adelay=") == len(effects.sounds)
    assert "amix=inputs=2:duration=first:normalize=0[aout]" in graph, "voice + sound design"
    assert "atrim=start=0.400" in graph, "the riser is shortened to the 1.1 s scene before the turn"


# ------------------------------------------------------------------ captions


def test_the_key_word_has_its_own_colour_and_size_in_the_captions() -> None:
    settings = Settings()
    words = [WordTiming(text=t, start=i * 0.5, end=i * 0.5 + 0.4) for i, t in enumerate(["Il", "perd", "tout."])]
    plain = build_ass(words, settings.captions, (1080, 1920))
    marked = build_ass(words, settings.captions, (1080, 1920), {1})
    assert settings.captions.emphasis_color not in plain
    assert marked.count(settings.captions.emphasis_color) >= 2, "coloured before and while it is spoken"
    assert rf"\fscx{settings.captions.emphasis_scale}" in marked
    assert settings.captions.emphasis_scale > settings.captions.highlight_scale


# ------------------------------------------------------------------ real renders


def _images(tmp_path: Path) -> list[Path]:
    return [make_color_image(tmp_path / f"{c}.png", c, "270x480") for c in COLORS]


def _silent_voice(path: Path, seconds: float) -> Path:
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=44100:cl=mono",
            "-t",
            str(seconds),
            str(path),
        ],
        check=True,
    )
    return path


def _empty_captions(path: Path) -> Path:
    path.write_text(build_ass([], Settings().captions, (1080, 1920)), encoding="utf-8")
    return path


def _render(tmp_path: Path, name: str, settings: Settings, effects: Effects | None) -> Path:
    out = tmp_path / f"{name}.mp4"
    Assembler(settings).assemble(
        _images(tmp_path),
        DURATIONS,
        _silent_voice(tmp_path / "voice.wav", sum(DURATIONS)),
        _empty_captions(tmp_path / "c.ass"),
        out,
        effects=effects,
    )
    return out


def _frames(video: Path) -> list[tuple[int, int, int]]:
    """Mean colour of the top of every frame (the captions are at the bottom)."""
    raw = subprocess.run(
        [
            "ffmpeg", "-v", "error", "-i", str(video), "-vf", "crop=iw:ih/4:0:0,scale=1:1",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ],
        capture_output=True,
        check=True,
    ).stdout  # fmt: skip
    return [(raw[i], raw[i + 1], raw[i + 2]) for i in range(0, len(raw), 3)]


NAMED = {
    "red": (255, 0, 0),
    "blue": (0, 0, 255),
    "green": (0, 128, 0),
    "yellow": (255, 255, 0),
    "magenta": (255, 0, 255),
}


def _label(pixel: tuple[int, int, int]) -> str:
    candidates = {**NAMED, "white": (255, 255, 255)}
    return min(candidates, key=lambda name: sum((a - b) ** 2 for a, b in zip(pixel, candidates[name], strict=True)))


def _cuts(video: Path) -> list[int]:
    """Frame of each change of picture: the first frame that is not the colour of the scene before."""
    labels = [_label(p) for p in _frames(video)]
    return [i for i in range(1, len(labels)) if labels[i] != labels[i - 1] and labels[i - 1] in NAMED]


def _all_effects(tmp_path: Path) -> tuple[Settings, Effects]:
    settings = _settings()
    settings.assembler.sfx.whoosh_on = "all"
    return settings, build_effects(
        settings, _timeline(), _scenes({1: "soudain", 3: "trois"}), AssemblyOptions(flash_scenes=[2])
    )


@pytest.mark.slow
@requires_ffmpeg
def test_effects_change_neither_the_duration_nor_the_cuts(tmp_path: Path) -> None:
    plain_settings = _settings(punch=False, impact=False, sfx=False, ducking=False)
    plain = _render(tmp_path, "plain", plain_settings, None)
    settings, effects = _all_effects(tmp_path)
    fancy = _render(tmp_path, "fancy", settings, effects)
    assert probe_duration(fancy) == pytest.approx(probe_duration(plain), abs=1 / FPS)
    assert probe_duration(fancy) == pytest.approx(sum(DURATIONS), abs=0.1)
    expected = [round(sum(DURATIONS[:i]) * FPS) for i in range(1, len(DURATIONS))]
    assert _cuts(plain) == pytest.approx(expected, abs=1)
    assert _cuts(fancy) == _cuts(plain), "every cut falls on the same frame with and without effects"
    assert len(_frames(fancy)) == len(_frames(plain))


@pytest.mark.slow
@requires_ffmpeg
def test_the_flash_is_white_at_the_start_of_the_chosen_scene_and_only_there(tmp_path: Path) -> None:
    settings, effects = _all_effects(tmp_path)
    labels = [_label(p) for p in _frames(_render(tmp_path, "fancy", settings, effects))]
    start = round(sum(DURATIONS[:2]) * FPS)
    assert labels[start] == "white", "the flash starts on the first frame of the scene"
    assert "white" not in labels[start + settings.assembler.flash.frames + 1 :]
    assert "white" not in labels[:start]
    assert labels[start + 8] == "green", "and the scene shows its own picture after it"


@pytest.mark.slow
@requires_ffmpeg
def test_sound_design_adds_energy_on_the_cuts_and_nothing_without_it(tmp_path: Path) -> None:
    settings, effects = _all_effects(tmp_path)
    with_sfx = _render(tmp_path, "with", settings, effects)
    muted_settings = _settings(sfx=False)
    muted = _render(tmp_path, "without", muted_settings, build_effects(muted_settings, _timeline(), _scenes()))

    def rms(video: Path, start: float, length: float) -> float:
        command = ["ffmpeg", "-v", "error", "-ss", str(start), "-t", str(length), "-i", str(video)]
        raw = subprocess.run([*command, "-f", "s16le", "-ac", "1", "-"], capture_output=True, check=True).stdout
        samples = array.array("h", raw[: len(raw) // 2 * 2])
        return (sum(s * s for s in samples) / max(1, len(samples))) ** 0.5

    cut = DURATIONS[0]
    assert rms(with_sfx, cut - 0.2, 0.4) > 200, "a whoosh is heard around the cut"
    assert rms(muted, cut - 0.2, 0.4) < 5, "nothing without the sound design"
    assert rms(muted, 0, sum(DURATIONS) - 0.1) < 5


# --------------------------------------------------------------------------- exact rules and edges (#215)


def test_a_key_group_is_found_at_the_very_end_and_as_the_whole_sentence() -> None:
    def spoken(*texts: str) -> list[WordTiming]:
        return [WordTiming(text=t, start=i * 0.3, end=i * 0.3 + 0.2) for i, t in enumerate(texts)]

    words = spoken("Un", "grand", "roi")
    assert find_emphasis(words, "grand roi") == 1, "a group that ends the sentence is found"
    assert find_emphasis(words, "Un grand roi") == 0, "so is a group that is the whole sentence"
    assert find_emphasis(words, "roi") == 2
    assert find_emphasis(words, "un grand roi énorme") is None, "longer than what was said"
    assert find_emphasis(words, "  ") is None and find_emphasis(words, "") is None
    assert find_emphasis([], "roi") is None


def test_the_flash_warning_is_singular_for_one_flash_and_plural_for_more() -> None:
    from video_pipeline.effects import limit_flashes

    starts = [0.0, 0.2, 0.4, 0.6, 5.0]
    kept, one = limit_flashes([0, 1, 2, 3], starts)
    assert len(kept) == 3 and one == [
        "flash retiré en scène 4 : pas plus de 3 flashs par seconde (sécurité pour les personnes photosensibles)"
    ]
    starts = [0.0, 0.1, 0.2, 0.3, 0.4, 0.5]
    kept, several = limit_flashes([0, 1, 2, 3, 4, 5], starts)
    assert len(kept) == 3
    assert several == [
        "flash retirés en scènes 4, 5, 6 : pas plus de 3 flashs par seconde "
        "(sécurité pour les personnes photosensibles)"
    ]


def test_what_the_cap_removed_is_counted_with_the_right_plural() -> None:
    from video_pipeline.effects import Sound, _count_removed

    def sounds(kind: str, n: int) -> list[Sound]:
        return [Sound(kind, 0.0, 0.0, Path("x.wav"), 0.0) for _ in range(n)]  # type: ignore[arg-type]

    assert _count_removed(sounds("whoosh", 1) + sounds("whoosh", 1)) == "2 whoosh"
    assert _count_removed(sounds("impact", 1)) == "1 impact"
    assert _count_removed(sounds("impact", 2)) == "2 impacts"
    assert _count_removed(sounds("riser", 1)) == "1 montée"
    assert (
        _count_removed(sounds("riser", 3) + sounds("impact", 2) + sounds("whoosh", 1))
        == "1 whoosh, 2 impacts, 3 montées"
    )
    assert _count_removed([]) == ""


def test_the_opening_sound_waits_for_a_quarter_of_a_second_after_the_first_word() -> None:
    from video_pipeline.effects import OPENING_SOUND_AFTER, _opening_instant

    def timeline(trigger_start: float) -> Timeline:
        words = [
            WordTiming(text="Edward", start=1.0, end=1.2),
            WordTiming(text="frappe", start=trigger_start, end=trigger_start + 0.2),
        ]
        scene = SceneTiming(index=0, text="Edward frappe", audio_path="", start=0.0, duration=3.0, words=words)
        return Timeline(voice_engine="x", scenes=[scene])

    scenes = [{"staging": {"trigger": "frappe"}}]
    on = AssemblyOptions()
    on.opening_sound = True
    assert OPENING_SOUND_AFTER == 0.25
    assert _opening_instant(scenes, timeline(1.25), on) == 1.25, "exactly a quarter of a second is enough"
    assert _opening_instant(scenes, timeline(1.24), on) is None, "a hair earlier would cover the first word"
    assert _opening_instant(scenes, timeline(2.0), on) == 2.0
    off = AssemblyOptions()
    off.opening_sound = False
    assert _opening_instant(scenes, timeline(2.0), off) is None
    assert _opening_instant([], timeline(2.0), on) is None
    assert _opening_instant(scenes, Timeline(voice_engine="x", scenes=[]), on) is None
    assert _opening_instant([{"staging": {}}], timeline(2.0), on) is None
    assert _opening_instant([{"staging": {"trigger": "absent"}}], timeline(2.0), on) is None


def test_a_trigger_word_is_one_word_of_the_text_in_french_messages() -> None:
    from video_pipeline.effects import trigger_problem

    assert trigger_problem("Edward frappe la table.", "Frappe") is None, "case and punctuation do not count"
    assert trigger_problem("Edward frappe la table.", "table") is None
    assert (
        trigger_problem("Edward frappe la table.", "") == "mot déclencheur vide : choisis un mot du texte de la scène"
    )
    assert (
        trigger_problem("Edward frappe la table.", "frappe la") == "le mot déclencheur fait 2 mots, un seul est attendu"
    )
    assert (
        trigger_problem("Edward frappe la table.", " chaise ")
        == "le mot déclencheur « chaise » n'est pas dans le texte de la scène"
    )
