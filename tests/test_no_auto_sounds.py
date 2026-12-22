"""The automatic sounds are gone (#285): what a validated video, an old file and the command must still do."""

from __future__ import annotations

import json
from pathlib import Path

from video_pipeline.assembler import Assembler
from video_pipeline.config import Settings
from video_pipeline.effects import AssemblyOptions, build_effects
from video_pipeline.stats import variants
from video_pipeline.validation import edit_fingerprint

from .test_edit_effects import DURATIONS, _scenes, _settings, _timeline

#: The edit fingerprint of an empty run with the default settings, computed with the code before #285. A change here
#: sends every validated Montage back to « à refaire »: it must be deliberate.
FINGERPRINT_BEFORE = "c987b3d8ffabf2f44843d4b7c53d186eb5a125529dcba331d7c9f8a8a24cfb2f"

OLD_CHOICES = {
    "flash_scenes": [1],
    "sfx": True,
    "whoosh_scenes": [1, 2],
    "impact_off_scenes": [0],
    "opening_sound": False,
    "title": True,
}


def test_a_montage_validated_before_keeps_its_fingerprint(tmp_path: Path) -> None:
    settings = Settings()
    settings.captions.font = "Montserrat"  # the font of then: changing it does redraw the captions (#322)
    assert edit_fingerprint(tmp_path, settings) == FINGERPRINT_BEFORE
    settings.captions.max_cps = 12  # a warning only: the video is the same
    assert edit_fingerprint(tmp_path, settings) == FINGERPRINT_BEFORE


def test_an_old_assembly_file_loads_and_is_not_rewritten(tmp_path: Path) -> None:
    path = tmp_path / "assembly.json"
    path.write_text(json.dumps(OLD_CHOICES), encoding="utf-8")
    before = path.read_bytes()
    assert AssemblyOptions.load(tmp_path) == AssemblyOptions(flash_scenes=[1])
    assert path.read_bytes() == before


def test_old_settings_with_the_removed_groups_still_load() -> None:
    settings = Settings.model_validate(
        {"assembler": {"sfx": {"enabled": True, "folder": "~/Sons"}, "impact": {"zoom": 0.05}, "fps": 25}}
    )
    assert settings.assembler.fps == 25 and not hasattr(settings.assembler, "sfx")


def test_a_key_word_gets_no_push_and_the_command_has_no_sound_input() -> None:
    settings = _settings()
    effects = build_effects(settings, _timeline(), _scenes({2: "soudain"}), AssemblyOptions(flash_scenes=[1]))
    cmd = Assembler(settings).build_command(
        [Path(f"{i}.png") for i in range(len(DURATIONS))],
        DURATIONS,
        Path("v.mp3"),
        Path("c.ass"),
        Path("o.mp4"),
        effects=effects,
    )
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert cmd.count("-i") == len(DURATIONS) + 1, "the voice and the images, nothing else"
    assert "adelay" not in graph and "[aout]" in graph
    assert "(on-" not in graph, "the camera does not push on the key word"


def test_an_old_manifest_with_the_removed_variant_is_still_compared() -> None:
    runs = [({"transitions": "beats", "music": "no"}, variants.RunStats())]
    comparisons, _unlogged = variants.compare(runs)
    assert "transitions" not in {comparison.key for comparison in comparisons}
