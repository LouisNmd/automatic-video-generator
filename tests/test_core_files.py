"""Safe writes and tolerant reads of ``core.files`` (#446)."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest
from pydantic import BaseModel

from video_pipeline.core import files


class Box(BaseModel):
    title: str = ""


@pytest.mark.parametrize("private", [True, False])
def test_a_crash_during_the_write_keeps_the_old_file_and_no_temporary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, private: bool
) -> None:
    path = tmp_path / "a.json"
    path.write_text("ancien", encoding="utf-8")

    def crash(*args: object) -> None:
        raise OSError("disque plein")

    monkeypatch.setattr(os, "replace", crash)
    with pytest.raises(OSError, match="disque plein"):
        files.write_text_atomic(path, "nouveau", private=private)
    assert path.read_text(encoding="utf-8") == "ancien"
    assert [p.name for p in tmp_path.iterdir()] == ["a.json"]


def test_each_format_of_json_is_kept(tmp_path: Path) -> None:
    data = {"é": [1]}
    files.write_json_atomic(tmp_path / "a.json", data)
    files.write_json_atomic(tmp_path / "b" / "b.json", data, newline=True, make_parents=True)
    bare = json.dumps(data, ensure_ascii=False, indent=2)
    assert (tmp_path / "a.json").read_bytes() == bare.encode()
    assert (tmp_path / "b" / "b.json").read_bytes() == (bare + "\n").encode()


def test_a_folder_that_is_gone_is_not_created_back_unless_asked(tmp_path: Path) -> None:
    with pytest.raises(OSError):
        files.write_text_atomic(tmp_path / "deleted" / "tasks.jsonl", "x")
    assert not (tmp_path / "deleted").exists()


@pytest.mark.skipif(os.name != "posix", reason="POSIX permissions")
def test_permissions_are_the_ones_each_writer_had(tmp_path: Path) -> None:
    previous = os.umask(0o022)
    try:
        files.write_json_atomic(tmp_path / "private.json", {})
        files.write_text_atomic(tmp_path / "usual.json", "{}")
    finally:
        os.umask(previous)
    assert stat.S_IMODE((tmp_path / "private.json").stat().st_mode) == 0o600
    assert stat.S_IMODE((tmp_path / "usual.json").stat().st_mode) == 0o644


@pytest.mark.parametrize("content", [None, b"", b"{half", b"\xff\xfe", b'{"title": 3}'])
def test_an_absent_or_broken_file_reads_as_nothing(tmp_path: Path, content: bytes | None) -> None:
    path = tmp_path / "a.json"
    if content is not None:
        path.write_bytes(content)
    assert files.read_model(path, Box) is None
    if content != b'{"title": 3}':
        assert files.read_json(path) is None


def test_a_good_file_is_read(tmp_path: Path) -> None:
    path = tmp_path / "a.json"
    path.write_text('{"title": "Été"}', encoding="utf-8")
    assert files.read_model(path, Box) == Box(title="Été")
    assert files.read_json(path) == {"title": "Été"}


def test_a_folder_setting_must_be_absolute() -> None:
    assert files.check_absolute("  ") == ""
    assert files.check_absolute("~/Musique") == "~/Musique"
    with pytest.raises(ValueError, match="chemin absolu"):
        files.check_absolute("Musique")
