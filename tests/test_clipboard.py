"""``pbcopy`` is run in UTF-8 and checked (#307)."""

from __future__ import annotations

import subprocess
from typing import Any

from video_pipeline.app.clipboard import copy_to_clipboard

TEXT = "é à ç œ — … 🎬 #histoire\n\nDeuxième ligne"


def fake(pasted: bytes | None = None, error: bool = False) -> tuple[list[tuple[list[str], dict[str, Any]]], Any]:
    calls: list[tuple[list[str], dict[str, Any]]] = []

    def run(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[bytes]:
        calls.append((cmd, kw))
        if error:
            raise subprocess.CalledProcessError(1, cmd)
        stdout = None
        if cmd == ["pbpaste"]:
            stdout = calls[0][1]["input"] if pasted is None else pasted
        return subprocess.CompletedProcess(cmd, 0, stdout=stdout)

    return calls, run


def test_the_text_goes_in_utf8_through_the_standard_input_only() -> None:
    calls, run = fake()
    assert copy_to_clipboard(TEXT, run) is True
    copy, paste = calls
    assert copy[0] == ["pbcopy"] and paste[0] == ["pbpaste"]
    assert copy[1]["input"] == TEXT.encode("utf-8")
    assert all(kw["env"]["LANG"] == kw["env"]["LC_ALL"] == "en_US.UTF-8" for _, kw in calls)


def test_a_garbled_or_failed_copy_is_reported() -> None:
    assert copy_to_clipboard(TEXT, fake(pasted=b"garbled")[1]) is False
    assert copy_to_clipboard(TEXT, fake(error=True)[1]) is False


def test_a_very_long_text_is_not_read_back() -> None:
    calls, run = fake()
    assert copy_to_clipboard("a" * 4001, run) is True
    assert [cmd for cmd, _ in calls] == [["pbcopy"]]
