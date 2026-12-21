"""Copy a text with ``pbcopy`` (#307).

``pbcopy`` reads its input in the encoding of the locale, and an app opened from the Finder has none: without
``LANG`` the accents and emojis of a caption are garbled. The text goes through the standard input only (never an
argument, never a log).
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable
from typing import Any

#: A longer text is copied but not read back.
MAX_CHECKED_CHARS = 4000
UTF8_LOCALE = "en_US.UTF-8"


def copy_to_clipboard(text: str, run: Callable[..., Any] | None = None) -> bool:
    """True when the clipboard now holds ``text``, checked with ``pbpaste``: an exit code is not enough."""
    run = run or subprocess.run
    env = {**os.environ, "LANG": UTF8_LOCALE, "LC_ALL": UTF8_LOCALE}
    data = text.encode("utf-8")
    try:
        run(["pbcopy"], input=data, check=True, timeout=10, env=env)
        if len(text) > MAX_CHECKED_CHARS:
            return True
        pasted = run(["pbpaste"], capture_output=True, check=True, timeout=10, env=env)
    except (OSError, subprocess.SubprocessError):
        return False
    return bool(pasted.stdout == data)
