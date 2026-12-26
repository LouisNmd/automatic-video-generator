"""Measure the two Claude calls of the « schéma animé » (#515) on real videos. PAYING: never run by tests or CI.

Run it by hand, with a real ``ANTHROPIC_API_KEY`` (about 0.25 $ per video), on videos that have their voice and their
drawings::

    python scripts/eval_diagram.py output/<newton> output/<darwin> output/<tartaglia> --out rapport/

To compare with the boxes of the three videos Louis judged, give one ``--reference`` folder per video, in the same
order (``git worktree add ../reference origin/reference/schema-anime``, then
``../reference/reference/schema_anime/donnees/newton/app``).

Every video is checked before the first paid call. The report is written again after each video, with the files Claude
filled in ``rapport/<video>/``, so that a later failure loses nothing already paid.

Each video is copied first: nothing in it changes. ``rapport/index.html`` shows each drawing with its boxes, the sheet
of each scene, what was refused at the first try, the cost and the measures. Louis judges it.

**The sentences and sheets of these videos must never enter a prompt**: a test checks it.
"""

from __future__ import annotations

import argparse
import base64
import html
import json
import shutil
import statistics
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from video_pipeline.core import costs
from video_pipeline.core import run_state as rs
from video_pipeline.core.config import Settings, load_settings, missing_setting
from video_pipeline.core.diagram_check import spoken_at
from video_pipeline.core.diagram_plan import (
    Box,
    DiagramPlan,
    Sightings,
    load_sightings,
    save_plan,
    save_sightings,
    sightings_path,
)
from video_pipeline.engines.diagram import planner, sighting
from video_pipeline.workflow import diagram

#: A head counts as found when its box overlaps the reference by this much.
_SAME_HEAD = 0.3


@dataclass
class Measures:
    named: int = 0
    found: int = 0
    overlaps: list[float] = field(default_factory=list)
    heads: int = 0
    heads_found: int = 0
    sheets: int = 0
    accepted: int = 0
    fallbacks: int = 0
    usd: float = 0.0


def iou(a: Box, b: Box) -> float:
    across = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    down = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    both = across * down
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - both
    return both / union if union > 0 else 0.0


def compare(work: diagram.Work, seen: Sightings, reference: Sightings, measures: Measures) -> None:
    """Objects the sentence names and the reference holds, and heads."""
    for i, timing in enumerate(work.timeline.scenes):
        mine, theirs = seen.scene(i), reference.scene(i)
        for thing in theirs.objects:
            if spoken_at(timing, thing.name.split()[-1]) is None:
                continue
            measures.named += 1
            same = mine.find(thing.name)
            if same:
                measures.found += 1
                measures.overlaps.append(iou(same.box, thing.box))
        measures.heads += len(theirs.heads)
        measures.heads_found += sum(
            any(iou(head, other) >= _SAME_HEAD for other in mine.heads) for head in theirs.heads
        )


def _overlay(path: Path, seen: Sightings, index: int) -> str:
    data, width, height = sighting.encoded(path, drawing=True)
    scene = seen.scene(index)
    boxes = [(o.box, o.name, "#d0021b") for o in scene.objects] + [(head, "", "#0066cc") for head in scene.heads]
    shapes = "".join(
        f'<rect x="{x0}" y="{y0}" width="{x1 - x0}" height="{y1 - y0}" fill="none" stroke="{colour}" '
        f'stroke-width="5" vector-effect="non-scaling-stroke"/>'
        f'<text x="{x0 + 8}" y="{y0 + 30}" fill="{colour}" font-size="28">{html.escape(name)}</text>'
        for (x0, y0, x1, y1), name, colour in (
            ((b[0] * width // 1000, b[1] * height // 1000, b[2] * width // 1000, b[3] * height // 1000), n, c)
            for b, n, c in boxes
        )
    )
    source = "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")
    return (
        f'<svg viewBox="0 0 {width} {height}"><image href="{source}" width="{width}" height="{height}"/>{shapes}</svg>'
    )


def check(runs: list[Path], references: list[Path | None]) -> None:
    """Refuse before anything is paid: every video and reference must be usable.

    Raises:
        ValueError: with all that is missing, in French.
    """
    problems = []
    for run, reference in zip(runs, references, strict=True):
        try:
            if not run.is_dir():
                raise ValueError("dossier introuvable")
            diagram.work(run)  # reads only
            if reference:
                load_sightings_from(reference)
        except (OSError, ValueError) as e:
            problems.append(f"- {run} : {e}")
    if problems:
        raise ValueError("Rien n'a été lancé ni payé :\n" + "\n".join(problems))


def measure(run: Path, settings: Settings, reference: Path | None, total: Measures, out: Path) -> str:
    """The two calls on a copy of ``run``, and its part of the report; what Claude filled is kept in ``out``."""
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / run.name
        shutil.copytree(run, copy, ignore=shutil.ignore_patterns("*.mp4", "*.mp3", "diagram", "costs.jsonl"))
        settings = rs.settings_of_run(copy, settings)
        work = diagram.work(copy)
        texts = [str(s.get("text", "")) for s in work.script.get("scenes") or []]
        names = {str(c.get("id")): str(c.get("name") or "") for c in work.script.get("cast") or []}
        refusals: dict[int, list[str]] = {}
        with costs.context(copy, "diagram"):
            seen = sighting.sight(settings, work.pictures, texts, names, work.plan, work.sightings)
            plan: DiagramPlan = planner.write_plan(
                settings, work.script, work.timeline, seen, work.plan, work.sheets, refusals=refusals
            )
        save_sightings(out / run.name, seen)
        save_plan(out / run.name, plan)
        usd = sum(entry.usd for entry in costs.load_entries(costs.journal_path(copy)))
        total.usd += usd
        total.sheets += len(work.sheets)
        total.accepted += len(work.sheets) - len(refusals)
        total.fallbacks += sum(plan.sheet(i).figure == "picture" for i in refusals)
        if reference:
            compare(work, seen, load_sightings_from(reference), total)
        blocks = []
        for i, picture in enumerate(sighting.drawings_of(copy, len(texts))):
            sheet = json.dumps(plan.sheet(i).model_dump(mode="json", exclude_defaults=True), ensure_ascii=False)
            refused = ""
            if i in refusals:
                refused = f"<p><b>Refus au premier essai :</b> {html.escape(' ; '.join(refusals[i]))}</p>"
            said = f"<p><b>Scène {i + 1}</b> « {html.escape(texts[i])} »</p>"
            blocks.append(
                f"<div class='scene'>{_overlay(picture.path, seen, i)}{said}"
                f"<p><code>{html.escape(sheet)}</code></p>{refused}</div>"
            )
    return f"<h2>{html.escape(run.name)} ({usd:.3f} $)</h2><div class='grid'>{''.join(blocks)}</div>"


def load_sightings_from(folder: Path) -> Sightings:
    """``sightings.json`` of a reference folder, or of a run."""
    if (folder / "sightings.json").is_file():
        return Sightings.model_validate_json((folder / "sightings.json").read_text(encoding="utf-8"))
    if not sightings_path(folder).is_file():
        raise ValueError(f"Aucun sightings.json dans {folder}")
    return load_sightings(folder)


def _share(part: int, whole: int) -> str:
    return f"{part / whole:.0%} ({part}/{whole})" if whole else "non mesuré"


def report(total: Measures, videos: list[str], model: str) -> str:
    median = f"{statistics.median(total.overlaps):.2f}" if total.overlaps else "non mesuré"
    rows = [
        ("Objets nommés par la phrase et trouvés (visé : 85 %)", _share(total.found, total.named)),
        ("Recouvrement médian avec la référence (visé : 0,6)", median),
        ("Têtes trouvées (visé : 95 %)", _share(total.heads_found, total.heads)),
        ("Fiches acceptées au premier essai (visé : 80 %)", _share(total.accepted, total.sheets)),
        ("Scènes en image seule faute de mieux (visé : 1 sur 8 au plus)", _share(total.fallbacks, total.sheets)),
        ("Coût total", f"{total.usd:.3f} $"),
    ]
    table = "".join(f"<tr><td>{name}</td><td>{value}</td></tr>" for name, value in rows)
    style = (
        "body{font-family:sans-serif;margin:24px}td{border:1px solid #ccc;padding:4px 12px}"
        ".grid{display:flex;flex-wrap:wrap;gap:16px}.scene{width:300px}svg{width:300px}code{white-space:pre-wrap}"
    )
    head = f"<!DOCTYPE html><meta charset='utf-8'><title>Schéma animé : mesure</title><style>{style}</style>"
    return f"{head}<h1>Schéma animé : mesure ({html.escape(model)})</h1><table>{table}</table>{''.join(videos)}"


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("runs", nargs="+", type=Path, help="Dossiers de vidéos")
    parser.add_argument("--out", type=Path, required=True, help="Dossier du rapport")
    parser.add_argument("--reference", type=Path, action="append", default=[], help="Cadres de référence, par vidéo")
    args = parser.parse_args()
    if args.reference and len(args.reference) != len(args.runs):
        parser.error("donnez un --reference par vidéo, dans le même ordre, ou aucun")
    settings, total = load_settings(), Measures()
    references = args.reference or [None] * len(args.runs)
    try:
        if not settings.anthropic_api_key:
            raise ValueError(missing_setting("ANTHROPIC_API_KEY"))
        check(args.runs, references)
    except ValueError as e:
        parser.exit(1, f"{e}\n")
    args.out.mkdir(parents=True, exist_ok=True)
    target, videos = args.out / "index.html", []
    for run, reference in zip(args.runs, references, strict=True):
        videos.append(measure(run, settings, reference, total, args.out))
        target.write_text(report(total, videos, settings.llm.model), encoding="utf-8")
    print(f"Rapport : {target} ({total.usd:.3f} $)")


if __name__ == "__main__":
    main()
