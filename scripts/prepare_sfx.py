"""Prepare the real sound effects (CC0) of the sound design (ticket #93).

The originals are downloaded by hand (``assets/sfx/A_TELECHARGER.md`` lists the pages, formats and names) into
``assets/sfx/_originaux/`` (not versioned). ``assets/sfx/plan.json`` is the to-do list: one entry per sound to add
(source page, licence, name of the original, ``trim``). For every entry of the plan whose original file is found, this
script cuts it (``trim``: [start, end] in seconds), adds short fades (no click), converts it to
mono 44.1 kHz 16 bits, brings its loudest sample to the same level as every other sound, and measures its real length
and the instant of its « hit » (``peak_seconds``) for ``effects.py``. It then adds it to ``sources.json`` (the
list of the files really shipped) and rewrites ``LICENSES.md``. Run it again whenever a source or a cut changes::

    python scripts/prepare_sfx.py              # prepare what can be prepared
    python scripts/prepare_sfx.py --list       # what is still to download
    python scripts/prepare_sfx.py --preview variantes.wav   # every variant in a row, to choose by ear

Nothing here uses the network: a file is never fetched from a mirror or a cache.
"""

from __future__ import annotations

import argparse
import array
import json
import subprocess
import sys
import wave
from datetime import date
from pathlib import Path
from typing import Any

SFX = Path(__file__).resolve().parent.parent / "assets" / "sfx"
ORIGINALS = SFX / "_originaux"
SOURCES = SFX / "sources.json"
PLAN = SFX / "plan.json"
LICENSES = SFX / "LICENSES.md"
KINDS = ("whoosh", "impact", "riser")
PEAK_DB = -1.0
FADE_IN, FADE_OUT = 0.005, 0.03
#: Lengths the sounds should have (seconds), as in the ticket: the preparation warns when a cut is outside them.
LENGTHS = {"whoosh": (0.35, 0.65), "impact": (0.25, 0.9), "riser": (1.4, 2.1)}


def load_sources(path: Path = SOURCES) -> list[dict[str, Any]]:
    data: list[dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))
    return data


def measure(path: Path) -> tuple[float, float]:
    """(length, instant of the loudest 20 ms window) of a 16-bit mono WAV file, in seconds."""
    with wave.open(str(path), "rb") as handle:
        rate, frames = handle.getframerate(), handle.getnframes()
        samples = array.array("h")
        samples.frombytes(handle.readframes(frames))
    window = max(1, rate // 50)
    best, best_at = -1, 0
    for start in range(0, max(1, len(samples) - window + 1), max(1, window // 2)):
        energy = sum(abs(v) for v in samples[start : start + window])
        if energy > best:
            best, best_at = energy, start
    return frames / rate, (best_at + window / 2) / rate


def _ffmpeg(args: list[str]) -> None:
    result = subprocess.run(["ffmpeg", "-v", "error", "-y", *args], capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg a échoué : {result.stderr.strip()}")


def _peak_db(path: Path) -> float:
    probe = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(path), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True,
        text=True,
    )
    lines = [line for line in probe.stderr.splitlines() if "max_volume" in line]
    if not lines:
        raise RuntimeError(f"niveau illisible : {path.name}")
    return float(lines[0].split("max_volume:")[1].split("dB")[0])


def prepare_file(original: Path, target: Path, trim: list[float] | None) -> None:
    """Cut, fade, convert and level one original into ``target``."""
    target.parent.mkdir(parents=True, exist_ok=True)
    start, end = (trim or [0.0, 0.0])[:2]
    cut = f"atrim=start={start}" + (f":end={end}" if end > start else "") + ",asetpts=PTS-STARTPTS,"
    length = (end - start) if end > start else None
    fades = f"afade=t=in:d={FADE_IN}"
    if length:
        fades += f",afade=t=out:st={max(0.0, length - FADE_OUT):.3f}:d={FADE_OUT}"
    temp = target.with_suffix(".tmp.wav")
    _ffmpeg(["-i", str(original), "-af", cut + fades, "-ar", "44100", "-ac", "1", "-sample_fmt", "s16", str(temp)])
    gain = PEAK_DB - _peak_db(temp)  # the same loudest sample for every sound: the volumes of the settings decide
    _ffmpeg(
        ["-i", str(temp), "-af", f"volume={gain:.2f}dB", "-ar", "44100", "-ac", "1", "-sample_fmt", "s16", str(target)]
    )
    temp.unlink()


def licences_markdown(entries: list[dict[str, Any]]) -> str:
    lines = [
        "# Sources et licences des bruitages",
        "",
        "Généré par `scripts/prepare_sfx.py` à partir de `sources.json` : ne pas modifier à la main.",
        "Conservé pour pouvoir répondre à une réclamation de droits faite par erreur.",
        "",
        "| Fichier | Source | Page | Licence | Téléchargé le | Traitement |",
        "|---|---|---|---|---|---|",
    ]
    for entry in entries:
        lines.append(
            f"| `{entry['file']}` | {entry['source']} ({entry['title']}) | {entry.get('url') or '-'} | "
            f"{entry['license']} | {entry.get('downloaded') or '-'} | {entry['processing']} |"
        )
    lines.append("")
    return "\n".join(lines)


def run(sfx: Path = SFX, originals: Path | None = None, today: str | None = None) -> list[str]:
    """Prepare every planned sound whose original is present; return what was done and what is missing (French)."""
    originals = originals or sfx / "_originaux"
    day = today or date.today().isoformat()
    entries = load_sources(sfx / "sources.json")
    plan_path = sfx / "plan.json"
    plan: list[dict[str, Any]] = json.loads(plan_path.read_text(encoding="utf-8")) if plan_path.exists() else []
    report: list[str] = []
    for item in plan:
        source = originals / item["original"]
        if not source.exists():
            report.append(f"à télécharger : {item['original']} → {item['file']} ({item['url']})")
            continue
        target = sfx / item["file"]
        trim = item.get("trim")
        prepare_file(source, target, trim)
        duration, peak = (round(v, 3) for v in measure(target))
        cut = f"découpe {trim[0]}-{trim[1]} s, " if trim else ""
        entry = {
            "file": item["file"],
            "kind": item["kind"],
            "title": item["title"],
            "source": item["source"],
            "url": item["url"],
            "license": item["license"],
            "downloaded": next((e.get("downloaded") for e in entries if e["file"] == item["file"]), None) or day,
            "processing": f"{cut}fondus {FADE_IN * 1000:g}/{FADE_OUT * 1000:g} ms, mono 44,1 kHz 16 bits, "
            f"normalisé à {PEAK_DB:g} dB",
            "duration": duration,
            "peak_seconds": peak,
        }
        entries = [e for e in entries if e["file"] != item["file"]] + [entry]
        low, high = LENGTHS[item["kind"]]
        flag = "" if low <= duration <= high else f" (hors de {low}-{high} s : ajustez `trim` dans plan.json)"
        report.append(f"préparé : {item['file']} ({duration} s, pic à {peak} s){flag}")
    entries.sort(key=lambda e: (KINDS.index(e["kind"]), e["file"]))
    (sfx / "sources.json").write_text(json.dumps(entries, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (sfx / "LICENSES.md").write_text(licences_markdown(entries), encoding="utf-8")
    return report


def preview(output: Path, sfx: Path = SFX) -> int:
    """Every variant of every type, one after the other with a short silence, in one file to listen to."""
    files = [p for kind in KINDS for p in sorted((sfx / kind).glob("*.wav"))]
    if not files:
        return 0
    listing = output.with_suffix(".txt")
    listing.write_text("\n".join(f"file '{p}'\nfile '{SFX / 'silence.wav'}'" for p in files), encoding="utf-8")
    _ffmpeg(["-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", "0.8", str(SFX / "silence.wav")])
    try:
        _ffmpeg(["-f", "concat", "-safe", "0", "-i", str(listing), "-ar", "44100", "-ac", "1", str(output)])
    finally:
        (SFX / "silence.wav").unlink(missing_ok=True)
        listing.unlink(missing_ok=True)
    print("Ordre : " + ", ".join(str(p.relative_to(sfx)) for p in files))
    return len(files)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="Show what is still to download and exit.")
    parser.add_argument("--preview", type=Path, help="Write a WAV chaining every variant, to choose by ear.")
    args = parser.parse_args()
    if args.preview:
        preview(args.preview)
        return 0
    for line in run():
        if not args.list or line.startswith("à télécharger"):
            print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
