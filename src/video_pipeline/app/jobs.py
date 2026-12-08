"""How the app starts an engine task: its own executable again, in worker mode.

The packaged app relaunches itself (``Video Generator worker …``); from the
repository, the current Python runs ``-m video_pipeline.main worker …``.
The keys of the keychain are added to the subprocess environment, and only
there; any key inherited from the app's own environment is dropped first,
so a key deleted in the settings is really gone for the next task.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from .keys import KEY_NAMES, worker_environment
from .store import settings_path


def worker_argv(*args: str, settings_json: Path | None = None) -> list[str]:
    """Command line of a worker task running ``video-gen <args>`` with the app's settings."""
    settings_json = settings_json or settings_path()
    if getattr(sys, "frozen", False):
        base = [sys.executable, "worker"]
    else:
        base = [sys.executable, "-m", "video_pipeline.main", "worker"]
    return [*base, "--settings-json", str(settings_json), *args]


def worker_env(workdir: Path, keys: dict[str, str] | None = None) -> dict[str, str]:
    """Environment of a worker task: app mode, the working folder, and the keys of the keychain."""
    env = {name: value for name, value in os.environ.items() if name not in KEY_NAMES}
    env |= {"VIDEO_GEN_APP": "1", "VIDEO_GEN_DATA": str(workdir), "PYTHONUNBUFFERED": "1"}
    env |= worker_environment() if keys is None else keys
    return env
