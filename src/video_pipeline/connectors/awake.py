"""Keep the Mac awake while a long task runs (#527): ``caffeinate``, tied to this process."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from loguru import logger

CAFFEINATE = Path("/usr/bin/caffeinate")


@contextmanager
def keep_awake() -> Iterator[None]:
    """No idle sleep while the block runs. Elsewhere than on macOS, or if it fails, the task just goes on."""
    process: subprocess.Popen[bytes] | None = None
    if CAFFEINATE.exists():
        try:
            # ``-w``: it ends with this process even if the process is killed.
            process = subprocess.Popen([str(CAFFEINATE), "-i", "-w", str(os.getpid())])
        except OSError as e:
            logger.debug(f"caffeinate indisponible : {e}")
    try:
        yield
    finally:
        if process is not None:
            process.terminate()
            process.wait()
