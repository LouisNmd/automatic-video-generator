"""When the release tests the update of the app (#386)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("tomllib")

REPO = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("needs_update_test", REPO / "scripts" / "needs_update_test.py")
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

PYPROJECT = '[project]\nversion = "1.0.0"\ndependencies = ["a>=1"]\n'


def test_nothing_of_the_update_changed() -> None:
    assert module.decide(["src/video_pipeline/workflow/pipeline.py", "README.md"], PYPROJECT, PYPROJECT)[0] is False


@pytest.mark.parametrize("path", ["src/video_pipeline/app/swap.sh", "packaging/smoke_test.py"])
def test_the_update_or_the_packaging_changed(path: str) -> None:
    wanted, reason = module.decide([path], PYPROJECT, PYPROJECT)
    assert wanted and path in reason


def test_the_version_alone_does_not_count_but_a_dependency_does() -> None:
    bumped = PYPROJECT.replace("1.0.0", "1.0.1")
    assert module.decide(["pyproject.toml"], PYPROJECT, bumped)[0] is False
    assert module.decide(["pyproject.toml"], PYPROJECT, PYPROJECT.replace("a>=1", "a>=2"))[0] is True


def test_without_a_tag_the_test_runs(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(module, "git", lambda *args: "")
    monkeypatch.setattr("sys.argv", ["needs_update_test.py"])
    module.main()
    assert capsys.readouterr().out.startswith("true\n")


def test_every_watched_path_exists() -> None:
    """A file moved without updating the list would silently stop testing the update."""
    assert [pattern for pattern in module.WATCHED if not list(REPO.glob(pattern))] == []
