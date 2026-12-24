"""Reading speed of the captions of real videos, to choose ``captions.max_cps`` from measures (#298).

Usage: ``python scripts/measure_reading.py output/<video> [output/<video> …]``. No network, nothing written.
"""

from __future__ import annotations

import sys
from pathlib import Path
from statistics import median, quantiles

from video_pipeline.core.config import load_settings
from video_pipeline.core.timeline import Timeline
from video_pipeline.engines.montage.captions import group_speeds


def summary(speeds: list[float]) -> str:
    high = quantiles(speeds, n=10)[-1] if len(speeds) > 1 else speeds[0]
    return f"médiane {median(speeds):.1f}, 90e centile {high:.1f}, maximum {max(speeds):.1f}"


def main(folders: list[str]) -> int:
    if not folders:
        print("Indiquez au moins un dossier de vidéo (output/…).")
        return 1
    config = load_settings().captions
    for folder in folders:
        path = Path(folder) / "timeline.json"
        if not path.exists():
            print(f"{folder} : pas de timeline.json")
            continue
        groups = [g for g in group_speeds(Timeline.load(path), config) if g.seconds > 0]
        if not groups:
            print(f"{folder} : aucun mot chronométré")
            continue
        over = sum(g.cps > config.max_cps for g in groups)
        print(f"{folder} : {len(groups)} groupes, {summary([g.cps for g in groups])} car./s")
        print(f"  au-dessus de {config.max_cps:g} : {over} ({100 * over / len(groups):.0f} %)")
        for scene in sorted({g.scene for g in groups}):
            print(f"  scène {scene + 1} : {summary([g.cps for g in groups if g.scene == scene])}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
