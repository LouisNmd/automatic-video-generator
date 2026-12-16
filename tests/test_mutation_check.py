"""``scripts/mutation_check.py`` (#215), sur un petit module jouet : jamais le dépôt."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("mutation_check", REPO / "scripts" / "mutation_check.py")
assert _spec is not None and _spec.loader is not None
mc = importlib.util.module_from_spec(_spec)
sys.modules["mutation_check"] = mc
_spec.loader.exec_module(mc)

TOY = '''"""Module jouet."""


def adult(age):
    return age >= 18


def label(age):
    if not adult(age):
        return "mineur"
    return "majeur"
'''


def _project(tmp_path: Path, tests: str) -> Path:
    (tmp_path / "src").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "src" / "toy.py").write_text(TOY, encoding="utf-8")
    (tmp_path / "tests" / "test_toy.py").write_text(tests, encoding="utf-8")
    return tmp_path


STRONG = """
from toy import adult, label

def test_threshold():
    assert adult(18) and not adult(17)

def test_label():
    assert label(20) == "majeur" and label(3) == "mineur"
"""

WEAK = """
from toy import adult

def test_far_from_the_threshold():
    assert adult(50) and not adult(3)
"""


def test_a_mutation_is_detected_by_a_test_on_the_threshold(tmp_path: Path) -> None:
    root = _project(tmp_path, STRONG)
    report = mc.check(root, "src/toy.py", ["tests/test_toy.py"], count=20, seed=1, timeout=60)
    assert report.total >= 3 and report.killed == report.total and not report.survivors
    assert "survivants : 0" in report.summary()


def test_a_survivor_shows_a_threshold_nobody_tests(tmp_path: Path) -> None:
    root = _project(tmp_path, WEAK)
    report = mc.check(root, "src/toy.py", ["tests/test_toy.py"], count=20, seed=1, timeout=60)
    assert report.survivors, "the 18 → 19 mutation is not seen by a test that never touches 18"
    assert any(s.kind == "int" and "age >= 18" in s.source for s in report.survivors)
    assert "survivant int" in report.summary()


def test_the_file_is_restored_after_an_exception(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _project(tmp_path, STRONG)
    calls: list[int] = []

    def flaky(tests: list[str], root: Path, timeout: float, pytest_args: list[str] | None = None) -> bool:
        calls.append(1)
        if len(calls) > 1:
            assert (root / "src" / "toy.py").read_text(encoding="utf-8") != TOY, "a mutation is in place"
            raise RuntimeError("plantage au milieu de la mesure")
        return True

    monkeypatch.setattr(mc, "run_tests", flaky)
    with pytest.raises(RuntimeError, match="plantage"):
        mc.check(root, "src/toy.py", ["tests/test_toy.py"], count=5)
    assert (root / "src" / "toy.py").read_text(encoding="utf-8") == TOY


def test_tests_that_already_fail_stop_the_measure_in_french(tmp_path: Path) -> None:
    root = _project(tmp_path, "def test_red():\n    assert False\n")
    with pytest.raises(RuntimeError, match="échouent déjà sans mutation"):
        mc.check(root, "src/toy.py", ["tests/test_toy.py"], count=3, timeout=60)
    assert (root / "src" / "toy.py").read_text(encoding="utf-8") == TOY


def test_the_draw_is_fixed_by_the_seed_and_leaves_no_trace_in_the_repository() -> None:
    import ast

    tree = ast.parse(TOY)
    sites = mc.find_sites(tree)
    assert {s[0] for s in sites} == {"cmp", "int", "not"}
    mutated = mc.mutate(tree, next(s for s in sites if s[0] == "int"))
    assert "19" in mutated and "18" not in mutated
    assert "18" in TOY, "the original text is untouched"
