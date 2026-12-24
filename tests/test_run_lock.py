"""One command at a time on a run."""

from __future__ import annotations

import subprocess
import sys
import threading
from pathlib import Path

import pytest

from video_pipeline.core.run_lock import LOCK_FILE, RunLockedError, is_locked, run_lock


def test_second_lock_is_refused_then_released(tmp_path: Path) -> None:
    errors: list[BaseException] = []

    with run_lock(tmp_path, "animate"):
        assert is_locked(tmp_path)
        assert "animate" in (tmp_path / LOCK_FILE).read_text()

        def other() -> None:
            try:
                with run_lock(tmp_path, "assemble"):
                    pass
            except BaseException as e:
                errors.append(e)

        thread = threading.Thread(target=other)
        thread.start()
        thread.join()
    assert len(errors) == 1 and isinstance(errors[0], RunLockedError)
    assert "déjà en cours de traitement" in str(errors[0])
    assert not is_locked(tmp_path)
    with run_lock(tmp_path):
        pass


def test_lock_is_released_after_an_exception(tmp_path: Path) -> None:
    with pytest.raises(ValueError), run_lock(tmp_path):
        raise ValueError("boom")
    assert not is_locked(tmp_path)
    with run_lock(tmp_path):
        assert is_locked(tmp_path)


def test_lock_is_reentrant_in_the_same_thread(tmp_path: Path) -> None:
    with run_lock(tmp_path, "generate"), run_lock(tmp_path, "resume"):
        assert is_locked(tmp_path)
    assert not is_locked(tmp_path)


def test_another_process_is_refused(tmp_path: Path) -> None:
    code = (
        "import sys; from pathlib import Path\n"
        "from video_pipeline.core.run_lock import run_lock, RunLockedError\n"
        "try:\n"
        "    with run_lock(Path(sys.argv[1])): pass\n"
        "except RunLockedError: sys.exit(3)\n"
    )
    with run_lock(tmp_path):
        assert subprocess.run([sys.executable, "-c", code, str(tmp_path)]).returncode == 3
    assert subprocess.run([sys.executable, "-c", code, str(tmp_path)]).returncode == 0
