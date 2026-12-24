"""Evaluate the image review on images Louis already judged (#434). PAYING: never run by tests or CI.

Run it by hand, with a real ``ANTHROPIC_API_KEY`` (about 0.10 $ per video)::

    python scripts/eval_images.py --out eval_images.md
    python scripts/eval_images.py output/<newton> output/<anticythere> --out eval_images.md

Without a run folder, it reviews the two sentences whose image Louis refused and prints the proposals beside what he
wanted. With run folders, it also reviews those videos, on a copy: they are not changed. Only text is written; Louis
judges the drawings himself.

**These judgments must never enter a prompt** (neither in ``shot_review.py`` nor in ``prompts/``): otherwise this
evaluation proves nothing. A test checks it.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

from video_pipeline.core.config import load_settings
from video_pipeline.core.script_models import Script
from video_pipeline.engines.images.shot_review import ShotReviewer
from video_pipeline.engines.images.visuals import load_script

# (spoken sentence, image Louis refused (French), image he wanted or did not refuse (French), its English plan)
CASES: list[tuple[str, str, str, str]] = [
    (
        "À l'époque, beaucoup de savants tiennent la lumière blanche pour pure, et accusent le verre de la teindre.",
        "Trois savants, un prisme à la main.",
        "Un savant montre un trait de lumière blanche qui traverse un verre teinté.",
        "Medium shot: three scholars stand together, each holding a glass prism",
    ),
    (
        "Sauf que, selon les lois de l'optique, Newton attendait un simple rond de lumière.",
        "Newton, mains dans les poches, regarde la lumière déviée par le prisme.",
        "Newton, élancé vers le mur, trace de la main un rond, que la longue bande de couleurs déborde.",
        "Medium shot: Newton, hands in his pockets, looks at the light bent by the prism",
    ),
]


def judged_script() -> Script:
    newton = {"id": "newton", "name": "Isaac Newton", "look": "a young man with long hair", "real_person": True}
    scenes = [
        {
            "text": sentence,
            "beat": "context" if i == 0 else "turn",
            "shot": {
                "frame": frame,
                "motion": "",
                "characters": ["newton"] if i else [],
                "camera": "static",
                "light": "daylight",
            },
            "claims": [],
        }
        for i, (sentence, _, _, frame) in enumerate(CASES)
    ]
    return Script.model_validate(
        {
            "title": "Newton",
            "hook": CASES[0][0],
            "description": "",
            "hashtags": [],
            "setting": "England, 1666",
            "palette": "warm",
            "cast": [newton],
            "scenes": scenes,
        }
    )


def evaluate(runs: list[Path]) -> str:
    settings = load_settings()
    reviewer = ShotReviewer(settings)
    lines = [f"# Relecture des images ({settings.llm.model})", ""]
    with tempfile.TemporaryDirectory() as tmp:
        result = reviewer.review(Path(tmp), judged_script())
    for scene in result.scenes:
        sentence, refused, wanted, _ = CASES[scene.index]
        lines += [
            f"## {sentence}",
            f"- Refusée par Louis : {refused}",
            f"- Attendue : {wanted}",
            f"- Verdict : {'forte (désaccord)' if scene.strong else 'faible'} : {scene.reason}",
            f"- Proposée : {scene.after_fr or 'rien'}" + (f" (refusée : {scene.refused})" if scene.refused else ""),
            "",
        ]
    for run in runs:
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / run.name
            shutil.copytree(run, copy, ignore=shutil.ignore_patterns("*.mp4", "*.mp3"))
            script = load_script(_read(copy / "script.json"))
            found = reviewer.review(copy, script)
        lines += [f"# {run.name}", ""]
        for scene in found.scenes:
            if scene.strong:
                continue
            lines += [
                f"## Scène {scene.index + 1} : {script.scenes[scene.index].text}",
                f"- Avant : {scene.before_fr or '(gardée)'}",
                f"- Après : {scene.after_fr or 'rien'}" + (f" (refusée : {scene.refused})" if scene.refused else ""),
                f"- Pourquoi : {scene.reason}",
                "",
            ]
    return "\n".join(lines) + "\n"


def _read(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("runs", nargs="*", type=Path, help="Dossiers de vidéos à relire aussi")
    parser.add_argument("--out", type=Path, help="Écrire le rapport dans ce fichier")
    args = parser.parse_args()
    report = evaluate(args.runs)
    if args.out:
        args.out.write_text(report, encoding="utf-8")
    sys.stdout.write(report)


if __name__ == "__main__":
    main()
