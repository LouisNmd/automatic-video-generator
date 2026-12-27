"""Running ffmpeg and ffprobe: the one place that starts them (``motion2d/writer.py`` pipes frames itself).

The command lines belong to the callers, which start them with :func:`..core.tools.ffmpeg` or ``ffprobe``; so do
the French error messages, different for each step.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any

from ..core.tools import ffmpeg, ffprobe


def run(
    command: Sequence[str], *, check: bool = False, timeout: float | None = None, text: bool = True
) -> subprocess.CompletedProcess[Any]:
    """Run one ffmpeg or ffprobe command, its output captured (decoded unless ``text`` is False)."""
    return subprocess.run(list(command), capture_output=True, text=text, check=check, timeout=timeout)


def run_reporting(command: Sequence[str], on_frame: Callable[[int], None]) -> subprocess.CompletedProcess[str]:
    """Run one ffmpeg encoding like :func:`run`, telling ``on_frame`` the number of frames written so far.

    The errors go to a file while the progress is read: FFmpeg never waits on a full pipe. The video is the same.
    """
    full = [command[0], "-progress", "pipe:1", "-nostats", *command[1:]]
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(full, stdout=subprocess.PIPE, stderr=errors, text=True)
        assert process.stdout is not None
        try:
            for line in process.stdout:
                name, _, value = line.strip().partition("=")
                if name == "frame" and value.isdigit():
                    on_frame(int(value))
            code = process.wait()
        except BaseException:  # stopped: FFmpeg is stopped too, as ``subprocess.run`` does
            process.kill()
            process.wait()
            raise
        finally:
            process.stdout.close()
        errors.seek(0)
        return subprocess.CompletedProcess(full, code, "", errors.read().decode(errors="replace"))


def decode_pcm(path: Path, rate: int, tempo: float = 1.0) -> bytes:
    """The sound of a file as mono 16-bit samples, ``tempo`` times faster with the same pitch."""
    faster = [] if tempo == 1.0 else ["-filter:a", f"atempo={tempo}"]
    command = [ffmpeg(), "-v", "error", "-i", str(path), *faster, "-ac", "1", "-ar", str(rate), "-f", "s16le", "-"]
    data: bytes = run(command, check=True, text=False).stdout
    return data


def encode_mp3(samples: bytes, rate: int, path: Path) -> None:
    """Write mono 16-bit samples as an mp3."""
    command = [ffmpeg(), "-v", "error", "-y", "-f", "s16le", "-ar", str(rate), "-ac", "1", "-i", "-"]
    command += ["-c:a", "libmp3lame", "-b:a", "192k", str(path)]
    subprocess.run(command, input=samples, capture_output=True, check=True)


def stream_size(path: Path) -> tuple[int, int]:
    """Width and height of the first video stream (or picture) of a file."""
    command = [ffprobe(), "-v", "error", "-select_streams", "v:0"]
    command += ["-show_entries", "stream=width,height", "-of", "json", str(path)]
    stream = json.loads(run(command, check=True).stdout)["streams"][0]
    return int(stream["width"]), int(stream["height"])


def probe_duration(media_path: Path) -> float:
    """Return the duration in seconds of an audio/video file using ffprobe."""
    result = run(
        [
            ffprobe(),
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "json",
            str(media_path),
        ],
        check=True,
    )
    return float(json.loads(result.stdout)["format"]["duration"])


def _scaled(size: tuple[int, int]) -> str:
    # ``accurate_rnd``: the same file always gives the same pixels, however it is read.
    return f"scale={size[0]}:{size[1]}:flags=bicubic+accurate_rnd,format=bgr24"


def frames(path: Path, size: tuple[int, int]) -> Iterator[bytes]:
    """The frames of a video, one at a time, as BGR 8-bit bytes at ``size``.

    Only one frame is held. FFmpeg is stopped and waited for when the caller stops early (close the iterator).
    A file that cannot be read gives no frame.
    """
    command = [ffmpeg(), "-v", "error", "-i", str(path), "-vf", _scaled(size)]
    command += ["-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    assert process.stdout is not None
    wanted = size[0] * size[1] * 3
    try:
        while len(data := process.stdout.read(wanted)) == wanted:
            yield data
    finally:
        process.kill()
        process.stdout.close()
        process.wait()


def frame_at(path: Path, index: int, target: Path, size: tuple[int, int]) -> None:
    """Write frame ``index`` (from 0) of a video to the picture ``target``, with the pixels :func:`frames` gives.

    Raises:
        RuntimeError: when the video has no such frame or cannot be read.
    """
    new = target.with_name(target.stem + ".new" + target.suffix)
    command = [ffmpeg(), "-v", "error", "-y", "-i", str(path), "-vf", f"select=eq(n\\,{index}),{_scaled(size)}"]
    command += ["-frames:v", "1", "-pix_fmt", "rgb24", str(new)]
    result = run(command)
    if result.returncode != 0 or not new.is_file():
        new.unlink(missing_ok=True)
        raise RuntimeError(f"FFmpeg n'a pas pu lire l'image {index} de {path.name} : {result.stderr[-500:]}")
    new.replace(target)


def escape_filter_path(path: Path | str) -> str:
    """Escape a file path so it can be used as an FFmpeg filter option value.

    FFmpeg parses filter graphs on two levels (option value, then graph), so
    special characters (``:``, ``'``, ``,``, ``;``, ``[``, ``]``, ``\\``) must be
    escaped twice. Windows backslashes are turned into forward slashes.
    """
    value = str(path).replace("\\", "/")
    for char in ("\\", "'", ":"):
        value = value.replace(char, "\\" + char)
    for char in ("\\", "'", "[", "]", ",", ";"):
        value = value.replace(char, "\\" + char)
    return value
