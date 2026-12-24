"""Titan One for the captions (#322)."""

from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

from video_pipeline.app import store
from video_pipeline.core.config import Settings
from video_pipeline.core.tools import ffmpeg
from video_pipeline.engines.montage import captions
from video_pipeline.engines.montage.caption_widths import ass_size, text_width

from .conftest import requires_ffmpeg

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("demo_fonts", ROOT / "scripts" / "demo_fonts.py")
assert spec and spec.loader
demo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(demo)


def test_the_default_font_is_shipped_with_its_licence_and_draws_french() -> None:
    path = ROOT / "assets" / "fonts" / "TitanOne-Regular.ttf"
    assert demo.family(path) == Settings().captions.font == "Titan One"
    assert demo.missing(path) == ""
    assert (ROOT / "assets" / "fonts" / "OFL-titanone.txt").exists()


def test_the_style_keeps_the_size_of_letters_and_fakes_no_bold() -> None:
    config = Settings().captions
    header = captions._header(config, (1080, 1920))
    assert "Style: Default,Titan One,66," in header and ",0,0,0,0,100,100" in header
    config.font = "Montserrat"
    assert "Style: Default,Montserrat,90," in captions._header(config, (1080, 1920))
    assert ass_size("Une autre", 90) == 90
    # Two words of 16 characters, the key word enlarged, fit the 960 px of the screen.
    assert text_width("IMPOSSIBLES MOMES", 90, "Titan One") * 1.35 < 960


@requires_ffmpeg
def test_libass_loads_the_shipped_font(tmp_path: Path) -> None:
    ass = tmp_path / "c.ass"
    event = "Dialogue: 0,0:00:00.00,0:00:01.00,Default,,0,0,0,,ÉTÉ 1518\n"
    ass.write_text(captions._header(Settings().captions, (270, 480)) + event, encoding="utf-8")
    command = [ffmpeg(), "-v", "verbose", "-f", "lavfi", "-i", "color=s=270x480:d=0.1"]
    command += ["-vf", f"ass={ass}:fontsdir={ROOT / 'assets' / 'fonts'}", "-f", "null", "-"]
    log = subprocess.run(command, capture_output=True, text=True, check=True).stderr
    assert "fontselect: (Titan One" in log and "TitanOne" in log.split("fontselect: (Titan One")[1].splitlines()[0]


def test_the_stored_default_follows_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VIDEO_GEN_APP_SUPPORT", str(tmp_path))
    store.settings_path().write_text(json.dumps({"captions": {"font": "Montserrat"}}), encoding="utf-8")
    store.migrate_settings()
    assert store.stored_settings_data()["captions"]["font"] == "Titan One"
    store.settings_path().write_text(json.dumps({"captions": {"font": "Montserrat"}}), encoding="utf-8")
    store.migrate_settings()
    assert store.stored_settings_data()["captions"]["font"] == "Montserrat"  # chosen again: kept


def test_the_stored_reading_threshold_follows_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VIDEO_GEN_APP_SUPPORT", str(tmp_path))
    # The font was already moved by the previous version: the threshold still follows.
    store.save_config(store.AppConfig(caption_font_migrated=True))
    stored = json.dumps({"captions": {"font": "Montserrat", "max_cps": 20.0}})
    store.settings_path().write_text(stored, encoding="utf-8")
    store.migrate_settings()
    assert store.stored_settings_data()["captions"] == {"font": "Montserrat", "max_cps": 30.0}
    store.settings_path().write_text(stored, encoding="utf-8")
    store.migrate_settings()
    assert store.stored_settings_data()["captions"]["max_cps"] == 20  # chosen again: kept


def test_the_stored_accroche_length_follows_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VIDEO_GEN_APP_SUPPORT", str(tmp_path))
    stored = json.dumps({"project": {"max_hook_words": 9}})
    store.settings_path().write_text(stored, encoding="utf-8")
    store.migrate_settings()
    assert store.stored_settings_data()["project"]["max_hook_words"] == 12
    store.settings_path().write_text(stored, encoding="utf-8")
    store.migrate_settings()
    assert store.stored_settings_data()["project"]["max_hook_words"] == 9  # chosen again: kept
