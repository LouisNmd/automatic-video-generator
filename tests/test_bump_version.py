"""``scripts/bump_version.py`` (#210), sur une copie des fichiers de version : jamais le dépôt."""

from __future__ import annotations

import importlib.util
import shutil
import sys
from datetime import date
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("bump_version", REPO / "scripts" / "bump_version.py")
assert _spec and _spec.loader
bump = importlib.util.module_from_spec(_spec)
sys.modules["bump_version"] = bump
_spec.loader.exec_module(bump)

FILES = [bump.INIT, bump.PYPROJECT, bump.PACKAGE, bump.LOCK, bump.OPENAPI]
ENTRY = "- **Une nouveauté.** Elle sert à tester.\n"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    for path in FILES:
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / path, tmp_path / path)
    (tmp_path / bump.CHANGELOG).write_text(
        f"# Journal des versions\n\n## Non publié\n\n{ENTRY}\n## 0.1.0 — mars 2026\n\n- Avant.\n", encoding="utf-8"
    )
    return tmp_path


def _all(root: Path) -> dict[str, str]:
    return bump.versions(root)


def test_the_next_version() -> None:
    assert bump.next_version("0.8.1", "patch") == "0.8.2"
    assert bump.next_version("0.8.1", "minor") == "0.9.0"
    assert bump.next_version("0.8.1", "major") == "1.0.0"
    assert bump.next_version("0.8.1", "patch", "2.3.4") == "2.3.4", "an exact version wins"


@pytest.mark.parametrize("bad", ["1.2", "v1.2.3", "1.2.3-beta", "a.b.c", "1.2.3\n", ""])
def test_a_badly_formed_version_is_refused(bad: str) -> None:
    if bad == "":
        assert bump.next_version("0.8.1", "patch", bad) == "0.8.2"  # empty = not given
        return
    with pytest.raises(bump.BumpError, match="mal formée"):
        bump.next_version("0.8.1", "patch", bad)


def test_the_five_places_change_and_nothing_else(root: Path) -> None:
    before = {p: (root / p).read_text(encoding="utf-8") for p in FILES}
    current = bump.current_version(root)
    bump.apply(root, "9.8.7", date(2026, 12, 16))
    assert set(_all(root).values()) == {"9.8.7"}
    for path in FILES:
        old, new = before[path].splitlines(), (root / path).read_text(encoding="utf-8").splitlines()
        assert len(old) == len(new)
        changed = [(a, b) for a, b in zip(old, new, strict=True) if a != b]
        assert changed and all(current in a and "9.8.7" in b and a.replace(current, "9.8.7") == b for a, b in changed)
    for path in (bump.PACKAGE, bump.LOCK, bump.OPENAPI):
        text = (root / path).read_text(encoding="utf-8")
        assert text.replace("9.8.7", current) == before[path], "identical byte for byte apart from the version"


@pytest.mark.parametrize(("day", "title"), [(date(2026, 12, 16), "décembre 2026"), (date(2027, 2, 3), "février 2027")])
def test_the_changelog_section_is_named_with_the_french_month(root: Path, day: date, title: str) -> None:
    bump.apply(root, "9.8.7", day)
    text = (root / bump.CHANGELOG).read_text(encoding="utf-8")
    assert f"## 9.8.7 — {title}\n\n{ENTRY}\n## 0.1.0" in text
    assert "Non publié" not in text


def _unchanged(root: Path, before: dict[str, str]) -> None:
    assert {str(p): (root / p).read_text(encoding="utf-8") for p in [*FILES, bump.CHANGELOG]} == before


@pytest.mark.parametrize(
    ("changelog", "message"),
    [
        ("# Journal\n\n## 0.1.0 — mars 2026\n\n- Avant.\n", "Rien à publier"),
        ("# Journal\n\n## Non publié\n\n\n## 0.1.0 — mars 2026\n\n- Avant.\n", "Rien à publier"),
        ("# Journal\n\n## Non publié\n", "Rien à publier"),
    ],
)
def test_nothing_to_publish_is_refused_before_any_write(root: Path, changelog: str, message: str) -> None:
    (root / bump.CHANGELOG).write_text(changelog, encoding="utf-8")
    before = {str(p): (root / p).read_text(encoding="utf-8") for p in [*FILES, bump.CHANGELOG]}
    with pytest.raises(bump.BumpError, match=message):
        bump.apply(root, "9.8.7", date(2026, 12, 16))
    _unchanged(root, before)


@pytest.mark.parametrize("target", ["0.8.1", "0.8.0", "0.1.0"])
def test_a_version_not_above_the_current_one_is_refused(root: Path, target: str) -> None:
    before = {str(p): (root / p).read_text(encoding="utf-8") for p in [*FILES, bump.CHANGELOG]}
    with pytest.raises(bump.BumpError, match="supérieure"):
        bump.apply(root, target, date(2026, 12, 16))
    _unchanged(root, before)


def test_a_missing_file_is_refused_before_any_write(root: Path) -> None:
    (root / bump.OPENAPI).unlink()
    before = {str(p): (root / p).read_text(encoding="utf-8") for p in FILES[:-1]}
    with pytest.raises(bump.BumpError, match="illisible"):
        bump.apply(root, "9.8.7", date(2026, 12, 16))
    assert {str(p): (root / p).read_text(encoding="utf-8") for p in FILES[:-1]} == before


def test_dry_run_writes_nothing_and_shows_the_lines(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    before = {str(p): (root / p).read_text(encoding="utf-8") for p in [*FILES, bump.CHANGELOG]}
    assert bump.main(["--root", str(root), "--version", "9.8.7", "--dry-run"]) == 0
    _unchanged(root, before)
    out = capsys.readouterr().out
    assert "9.8.7" in out and "pyproject.toml" in out and "frontend/openapi.json" in out and "décembre" in out


def test_check_fails_when_a_file_differs(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert bump.main(["--root", str(root), "--check"]) == 0
    path = root / bump.OPENAPI
    path.write_text(path.read_text(encoding="utf-8").replace(bump.current_version(root), "0.0.1", 1), encoding="utf-8")
    assert bump.main(["--root", str(root), "--check"]) == 1
    assert "ne concordent pas" in capsys.readouterr().out


def test_the_command_line_bumps_and_refuses_in_french(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    major, minor, _ = bump.current_version(root).split(".")
    assert bump.main(["--root", str(root), "--bump", "minor"]) == 0
    assert set(_all(root).values()) == {f"{major}.{int(minor) + 1}.0"}
    (root / bump.CHANGELOG).write_text("# Journal\n", encoding="utf-8")
    assert bump.main(["--root", str(root), "--bump", "patch"]) == 1
    assert "Rien à publier" in capsys.readouterr().err
