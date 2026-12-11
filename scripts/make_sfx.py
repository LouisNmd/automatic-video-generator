"""Synthesise the fallback sounds of the sound design with FFmpeg (``assets/sfx/<type>/synth_01.wav``).

These are only the stand-ins used while no real CC0 recording has been added (ticket #93, see
``scripts/prepare_sfx.py`` and ``assets/sfx/A_TELECHARGER.md``). No third-party sound bank, so no licence question: the
sounds are made of noise and sine waves, and the same command always gives the same files::

    python scripts/make_sfx.py

The files are committed (a few tens of kilobytes). Files in ``<data>/assets/sfx/<type>/`` replace the ones of the app.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "assets" / "sfx"
FORMAT = "aresample=44100,aformat=sample_fmts=s16:channel_layouts=mono"

#: name → (inputs, filter graph producing [out]).
RECIPES: dict[str, tuple[list[str], str]] = {
    # Pink noise swept through three band-pass filters, low to high, with a soft attack and release: 0.5 s.
    "whoosh": (
        [
            "anoisesrc=d=0.25:c=pink:r=44100:seed=7:a=0.9",
            "anoisesrc=d=0.25:c=pink:r=44100:seed=8:a=0.9",
            "anoisesrc=d=0.25:c=pink:r=44100:seed=9:a=0.9",
        ],
        "[0]bandpass=f=500:w=400[a];[1]bandpass=f=1600:w=900[b];[2]bandpass=f=4200:w=1800[c];"
        "[a][b]acrossfade=d=0.12[ab];[ab][c]acrossfade=d=0.12,"
        "afade=t=in:d=0.12,afade=t=out:st=0.2:d=0.2,volume=2.2," + FORMAT + "[out]",
    ),
    # A low sine that falls and dies, over a very short click of noise: 0.45 s.
    "impact": (
        [
            "aevalsrc='sin(2*PI*(48*t+90*t*exp(-14*t)))*exp(-6.5*t)':d=0.45:s=44100",
            "anoisesrc=d=0.05:c=white:r=44100:seed=3:a=0.5",
        ],
        "[1]afade=t=out:d=0.05,apad=whole_dur=0.45[click];[0][click]amix=inputs=2:normalize=0:duration=longest,"
        "alimiter=limit=0.9," + FORMAT + "[out]",
    ),
    # A sine that rises in pitch with noise that swells, 1.5 s, ending on its loudest point (the cut).
    "riser": (
        ["aevalsrc='sin(2*PI*(180*t+260*t*t))':d=1.5:s=44100", "anoisesrc=d=1.5:c=pink:r=44100:seed=5:a=0.6"],
        "[1]highpass=f=900,afade=t=in:d=1.5[n];[0]afade=t=in:d=1.5:curve=exp[t];"
        "[t][n]amix=inputs=2:normalize=0:duration=longest,alimiter=limit=0.9," + FORMAT + "[out]",
    ),
}


def normalise(path: Path, peak_db: float = -1.0) -> bool:
    """Bring the loudest sample of ``path`` to ``peak_db``: the mix then only depends on the volumes of the settings."""
    probe = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(path), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True,
        text=True,
    )
    found = [line for line in probe.stderr.splitlines() if "max_volume" in line]
    if probe.returncode != 0 or not found:
        print(f"{path.name} : niveau illisible\n{probe.stderr}", file=sys.stderr)
        return False
    gain = peak_db - float(found[0].split("max_volume:")[1].split("dB")[0])
    tmp = path.with_suffix(".tmp.wav")
    result = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-i",
            str(path),
            "-af",
            f"volume={gain:.2f}dB",
            "-ar",
            "44100",
            "-ac",
            "1",
            str(tmp),
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        print(f"{path.name} : échec de ffmpeg\n{result.stderr}", file=sys.stderr)
        return False
    tmp.replace(path)
    return True


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, (inputs, graph) in RECIPES.items():
        cmd = ["ffmpeg", "-v", "error", "-y"]
        for source in inputs:
            cmd += ["-f", "lavfi", "-i", source]
        target = OUT / name / "synth_01.wav"
        target.parent.mkdir(parents=True, exist_ok=True)
        cmd += ["-filter_complex", graph, "-map", "[out]", "-ar", "44100", "-ac", "1", str(target)]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            print(f"{name} : échec de ffmpeg\n{result.stderr}", file=sys.stderr)
            return 1
        if not normalise(target):
            return 1
        print(f"{name}/synth_01.wav écrit ({target.stat().st_size // 1024} Ko)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
