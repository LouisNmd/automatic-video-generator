#!/usr/bin/env python3
"""Prepare the CC0 music of ``assets/music`` from the originals (ticket #94). Reproducible, no network.

Usage:
    python scripts/prepare_music.py --list     what is planned and what is missing
    python scripts/prepare_music.py            prepare every verified track whose original is in _originaux/

The originals (``assets/music/_originaux/``, ignored by git) are downloaded by hand from the track pages listed in
``plan.json``. A track is only prepared when ``license_verified`` and ``vocals_verified`` (no sung words, checked by
listening) are true in ``plan.json``: the person who adds it
has read the licence **on the track page** (CC0 only: no CC BY, no « royalty-free » platform licence).

For each track: loudness normalised to -20 LUFS (``loudnorm``), cut to ``max_seconds`` with a fade-out, MP3 stereo
44.1 kHz at 128 kbps. ``catalog.json`` and ``LICENSES.md`` are rewritten from ``plan.json``.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import date
from pathlib import Path

MUSIC = Path(__file__).resolve().parents[1] / "assets" / "music"
ORIGINALS = MUSIC / "_originaux"
TARGET_LUFS = -20
BITRATE = "128k"
FADE = 2.0


def ffmpeg_tool(name: str) -> str:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from video_pipeline.core import tools

    return str(tools.ffmpeg() if name == "ffmpeg" else tools.ffprobe())


def duration(path: Path) -> float:
    out = subprocess.run(
        [ffmpeg_tool("ffprobe"), "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True,
        text=True,
        check=True,
    )
    return float(out.stdout.strip())


def prepare(entry: dict, target: Path) -> float:
    """Cut, normalise and encode one track; returns the length of the result in seconds."""
    source = ORIGINALS / entry["original"]
    start = float(entry.get("start_seconds", 0))
    length = min(float(entry.get("max_seconds", 150)), max(1.0, duration(source) - start))
    fade_start = max(0.0, length - FADE)
    # start_seconds is kept in the catalogue (the app seeks there at mix time): the file starts at 0 here.
    filters = f"atrim=0:{length:.3f},afade=t=out:st={fade_start:.3f}:d={FADE},loudnorm=I={TARGET_LUFS}:TP=-1.5:LRA=11"
    subprocess.run(
        [
            ffmpeg_tool("ffmpeg"),
            "-v",
            "error",
            "-y",
            "-i",
            str(source),
            "-vn",
            "-af",
            filters,
            "-ar",
            "44100",
            "-ac",
            "2",
            "-b:a",
            BITRATE,
            str(target),
        ],
        check=True,
    )
    return duration(target)


def licences(catalog: list[dict]) -> str:
    lines = [
        "# Licences des musiques",
        "",
        "Fichier généré par `scripts/prepare_music.py` : ne pas modifier à la main.",
        "Seules les musiques **CC0** (domaine public) et **sans paroles** sont acceptées,",
        "vérifiées sur la page de chaque morceau et à l'écoute.",
        "",
    ]
    if not catalog:
        lines.append("Aucune musique n'est encore livrée (voir `A_TELECHARGER.md`).")
    for track in catalog:
        lines += [
            f"## {track['title']} — {track['artist']}",
            f"- Fichier : `{track['file']}` ({track['mood']}, {track['duration']:.0f} s)",
            f"- Licence : {track['license']}",
            f"- Page : {track['url']}",
            f"- Téléchargée le : {track['downloaded']}",
            f"- Traitement : {track['processing']}",
            "",
        ]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--list", action="store_true", help="Montre ce qui est prévu et ce qui manque")
    args = parser.parse_args()
    plan = json.loads((MUSIC / "plan.json").read_text(encoding="utf-8"))
    if args.list:
        for entry in plan:
            have = (ORIGINALS / entry["original"]).exists()
            verified = entry.get("license_verified", False)
            no_vocals = entry.get("vocals_verified", False)
            print(
                f"{entry['id']:<22} {entry['mood']:<18} original : {'oui' if have else 'NON'}  "
                f"licence vérifiée : {'oui' if verified else 'NON'}  "
                f"sans paroles vérifié : {'oui' if no_vocals else 'NON'}"
            )
        return 0

    catalog_path = MUSIC / "catalog.json"
    old = {t["id"]: t for t in json.loads(catalog_path.read_text(encoding="utf-8"))}
    catalog: list[dict] = []
    for entry in plan:
        source = ORIGINALS / entry["original"]
        if not entry.get("license_verified", False):
            print(f"- {entry['id']} : licence CC0 pas encore vérifiée sur la page du morceau, ignoré")
            continue
        if not entry.get("vocals_verified", False):
            print(f"- {entry['id']} : absence de paroles pas encore vérifiée à l'écoute (vocals_verified), ignoré")
            continue
        if not source.exists():
            print(f"- {entry['id']} : original absent ({source.name}), ignoré")
            continue
        target = MUSIC / f"{entry['id']}.mp3"
        seconds = prepare(entry, target)
        print(f"+ {entry['id']} : {seconds:.0f} s, {target.stat().st_size / 1e6:.1f} Mo")
        catalog.append(
            {
                "id": entry["id"],
                "title": entry["title"],
                "artist": entry["artist"],
                "mood": entry["mood"],
                "duration": round(seconds, 1),
                "file": target.name,
                "url": entry["url"],
                "license": entry["license"],
                "downloaded": old.get(entry["id"], {}).get("downloaded") or date.today().isoformat(),
                "processing": f"coupée à {entry.get('max_seconds', 150)} s, fondu de sortie, "
                f"loudnorm {TARGET_LUFS} LUFS, MP3 {BITRATE}",
                "start_seconds": float(entry.get("start_seconds", 0)),
                "vocals": False,  # vocals_verified is required above: only instrumental tracks are prepared
            }
        )
    catalog_path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (MUSIC / "LICENSES.md").write_text(licences(catalog), encoding="utf-8")
    total = sum((MUSIC / t["file"]).stat().st_size for t in catalog)
    print(f"{len(catalog)} musique(s), {total / 1e6:.1f} Mo au total (limite conseillée : 20 Mo)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
