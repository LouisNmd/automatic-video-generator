"""Preparing a sound effect: cut, fades, mono 44.1 kHz 16 bits, one common peak level.

Shared by ``scripts/prepare_sfx.py`` (the sounds shipped with the app) and by the sounds the user generates and keeps
(``sfx_generator.keep_sfx``): the same chain gives the same sound. Every call goes through :func:`tools.ffmpeg`.
"""

from __future__ import annotations

import subprocess
import wave
from pathlib import Path

from .tools import ffmpeg

#: Loudest sample of every prepared sound: the volumes of the settings decide the real loudness.
PEAK_DB = -1.0
FADE_IN, FADE_OUT = 0.005, 0.03
#: Below this level the beginning and the end of a generated sound are silence and are cut (dB).
SILENCE_DB = -50.0
#: What stays of the silence around the cut, so that a soft attack is not clipped (seconds).
SILENCE_MARGIN = 0.01
#: A sound shorter than this once the silence is cut is refused (it is empty).
MIN_SECONDS = 0.05


_MONO = ["-ar", "44100", "-ac", "1", "-sample_fmt", "s16"]


def run_ffmpeg(args: list[str]) -> None:
    result = subprocess.run([ffmpeg(), "-v", "error", "-y", *args], capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg a échoué : {result.stderr.strip()}")


def peak_db(path: Path) -> float:
    """Loudest sample of a file, in dB (``volumedetect``)."""
    probe = subprocess.run(
        [ffmpeg(), "-hide_banner", "-i", str(path), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True,
        text=True,
    )
    lines = [line for line in probe.stderr.splitlines() if "max_volume" in line]
    if not lines:
        raise RuntimeError(f"niveau illisible : {path.name}")
    return float(lines[0].split("max_volume:")[1].split("dB")[0])


def wav_seconds(path: Path) -> float:
    with wave.open(str(path), "rb") as handle:
        return handle.getnframes() / float(handle.getframerate())


def _trim_silence_filter() -> str:
    """Silence cut at the start, then (the file turned around) at the end."""
    one = f"silenceremove=start_periods=1:start_threshold={SILENCE_DB:g}dB:start_silence={SILENCE_MARGIN}"
    return f"{one},areverse,{one},areverse"


def prepare_file(original: Path, target: Path, trim: list[float] | None, *, cut_silence: bool = False) -> None:
    """Cut, fade, convert and level one original into ``target``.

    ``trim`` is ``[start, end]`` in seconds (``end`` 0 = to the end). ``cut_silence`` first removes the silence at
    both ends (a generated sound), and then fades the whole of what is left.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(".tmp.wav")
    cleaned = target.with_suffix(".clean.wav")
    try:
        if cut_silence:
            run_ffmpeg(
                [
                    "-i",
                    str(original),
                    "-af",
                    _trim_silence_filter(),
                    "-ar",
                    "44100",
                    "-ac",
                    "1",
                    "-sample_fmt",
                    "s16",
                    str(cleaned),
                ]
            )
            kept = wav_seconds(cleaned)
            if kept < MIN_SECONDS:
                raise ValueError("Ce son est vide ou presque : générez-en un autre.")
            original, trim = cleaned, [0.0, kept]
        start, end = (trim or [0.0, 0.0])[:2]
        cut = f"atrim=start={start}" + (f":end={end}" if end > start else "") + ",asetpts=PTS-STARTPTS,"
        length = (end - start) if end > start else None
        fades = f"afade=t=in:d={FADE_IN}"
        if length:
            fades += f",afade=t=out:st={max(0.0, length - FADE_OUT):.3f}:d={FADE_OUT}"
        run_ffmpeg(
            ["-i", str(original), "-af", cut + fades, "-ar", "44100", "-ac", "1", "-sample_fmt", "s16", str(temp)]
        )
        gain = PEAK_DB - peak_db(temp)  # the same loudest sample for every sound
        run_ffmpeg(
            [
                "-i",
                str(temp),
                "-af",
                f"volume={gain:.2f}dB",
                "-ar",
                "44100",
                "-ac",
                "1",
                "-sample_fmt",
                "s16",
                str(target),
            ]
        )
    finally:
        temp.unlink(missing_ok=True)
        cleaned.unlink(missing_ok=True)
