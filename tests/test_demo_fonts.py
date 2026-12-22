"""The candidate caption fonts (#322): licensed, complete for French, and found by their family name."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("demo_fonts", ROOT / "scripts" / "demo_fonts.py")
assert spec and spec.loader
demo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(demo)


def test_each_candidate_has_every_french_character_and_its_licence():
    assert len(demo.FILES) == 5
    for stem in demo.FILES:
        path = demo.CANDIDATES / f"{stem}.ttf"
        assert demo.missing(path) == "", stem
        name = demo.family(path)
        licence = demo.CANDIDATES / f"OFL-{name.replace(' ', '').lower()}.txt"
        assert "SIL Open Font License, Version 1.1" in licence.read_text(encoding="utf-8")


def test_the_current_font_is_read_the_same_way():
    assert demo.family(demo.REFERENCE).startswith("Montserrat")
