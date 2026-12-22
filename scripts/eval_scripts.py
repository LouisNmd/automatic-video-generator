"""Compare two versions of the script prompt on a few subjects (ticket #80).

Run it by hand, with a real ``ANTHROPIC_API_KEY`` (about 0.50 $ for the five subjects)::

    python scripts/eval_scripts.py --prompt new --out eval_new.md
    python scripts/eval_scripts.py --prompt old --out eval_old.md

``--prompt old`` needs ``--old-prompt FILE``: the previous ``prompts/script_system.txt`` (for example
``git show main~1:prompts/script_system.txt``). For each subject the report shows the spoken texts and a
« naive viewer » reading (who is who, missing links, unknown words), so the two prompts can be compared
side by side. Nothing here runs in the app.

``--compare --old-prompt FILE`` (ticket #359) writes both versions of three subjects side by side in one blind
report: which column is which is only said at the end of the file. About 1 to 2 $ with the fact-checks (an estimate)::

    git show origin/main:prompts/script_system.txt > ancien_prompt.txt
    ANTHROPIC_API_KEY=… python scripts/eval_scripts.py --compare --old-prompt ancien_prompt.txt
"""

from __future__ import annotations

import argparse
import random
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from video_pipeline import costs
from video_pipeline.app.costs_report import run_total
from video_pipeline.config import Settings, load_settings, with_duration
from video_pipeline.fact_checker import FactChecker
from video_pipeline.llm import LLMClient
from video_pipeline.rhythm import connectors_in, rhythm_problems
from video_pipeline.script_generator import ScriptGenerator, strip_prompt_comments
from video_pipeline.script_models import Script, validate_script
from video_pipeline.script_review import ScriptReviewer, spoken_texts

SUBJECTS = [
    "Le chien brun",
    "Edward VIII et l'abdication de 1936",
    "Le naufrage du Titanic",
    "La peste noire à Marseille",
    "L'incendie de la bibliothèque d'Alexandrie",
]


#: Subjects of the blind comparison (#359), with the duration of each video.
COMPARE_SUBJECTS: list[tuple[str, tuple[int, int]]] = [
    ("Henry Cavendish pèse la Terre", (35, 50)),
    ("Le mécanisme d'Anticythère", (70, 90)),
    ("Le naufrage du Titanic", (35, 50)),
]


@dataclass
class Draft:
    """One script of the comparison and what is judged about it."""

    texts: list[str]
    claims: list[str]
    attempts: int
    unmet: list[str]
    points: list[str]
    doubts: list[str]
    cost: float


def _draft(
    settings: Settings, llm: LLMClient, prompt: str, subject: str, duration: tuple[int, int], folder: Path
) -> Draft:
    calls = 0

    class Generator(ScriptGenerator):
        @staticmethod
        def _load_system_prompt() -> str:
            return prompt

    class Counting:
        def parse(self, system: str, user: str, schema: type[Any], **kwargs: Any) -> Any:
            nonlocal calls
            calls += schema is Script
            return llm.parse(system, user, schema, **kwargs)

        def __getattr__(self, name: str) -> Any:
            return getattr(llm, name)

    with costs.context(run_dir=folder, step="script"):
        data = Generator(settings, llm=Counting()).generate(  # type: ignore[arg-type]
            subject, folder / "script.json", duration=duration
        )
        review = ScriptReviewer(settings, llm).review(data)
        report = FactChecker(settings, llm).check(data)
    script = Script.model_validate(data)
    return Draft(
        texts=spoken_texts(data),
        claims=[claim for scene in script.scenes for claim in scene.claims],
        attempts=calls,
        unmet=validate_script(script, with_duration(settings, duration), require_motion=True),
        points=[f"scène {i.scene} ({i.kind}) : {i.explanation}" for i in review.issues],
        doubts=[f"{c.verdict} : {c.claim}" for c in report.checks if c.verdict != "confirmed"],
        cost=run_total(folder) or 0.0,
    )


def _cell(texts: list[str], index: int) -> str:
    return texts[index].replace("|", "\\|").replace("\n", " ") if index < len(texts) else ""


def blind_report(results: list[tuple[str, Draft, Draft]], rng: random.Random) -> str:
    """``(subject, old, new)`` side by side as « A » and « B », shuffled; the answer comes last."""
    lines = ["# Comparaison des scripts, à l'aveugle", ""]
    answers: list[str] = []
    for subject, old, new in results:
        swapped = rng.random() < 0.5
        a, b = (new, old) if swapped else (old, new)
        answers.append(
            f"- {subject} : A = {'nouveau' if swapped else 'ancien'}, B = {'ancien' if swapped else 'nouveau'}"
        )
        lines += [f"## {subject}", "", "| Scène | A | B |", "| --- | --- | --- |"]
        lines += [
            f"| {i} | {_cell(a.texts, i)} | {_cell(b.texts, i)} |" for i in range(max(len(a.texts), len(b.texts)))
        ]
        for name, draft in (("A", a), ("B", b)):
            lines += ["", f"### {name}", "", f"Essais : {draft.attempts} ; coût : {draft.cost:.2f} $"]
            for title, items in (
                ("Règles non respectées", draft.unmet),
                ("Points de relecture", draft.points),
                ("Faits non confirmés", draft.doubts),
                ("Affirmations", draft.claims),
            ):
                lines += [f"{title} : {len(items)}"] + [f"- {item}" for item in items]
        lines.append("")
    total = sum(old.cost + new.cost for _, old, new in results)
    lines += [f"Coût total : {total:.2f} $", "", "---", "", "## Réponse (à lire après avoir choisi)", "", *answers]
    return "\n".join(lines) + "\n"


def compare(settings: Settings, llm: LLMClient, old_prompt: str, out: Path) -> None:
    new_prompt = ScriptGenerator._load_system_prompt()
    old_prompt = strip_prompt_comments(old_prompt)
    work = Path(tempfile.mkdtemp(prefix="eval_compare_"))
    results = []
    for index, (subject, duration) in enumerate(COMPARE_SUBJECTS):
        print(f"{subject}…")
        old, new = (
            _draft(settings, llm, prompt, subject, duration, work / f"{index}_{name}")
            for name, prompt in (("x", old_prompt), ("y", new_prompt))
        )
        results.append((subject, old, new))
    out.write_text(blind_report(results, random.Random()), encoding="utf-8")


def _rhythm_report(script: object) -> list[str]:
    """Relances, key words and connectors flagged (ticket #83), to judge by eye that the pacing really improved."""
    parsed = Script.model_validate(script)
    texts = [scene.text for scene in parsed.scenes]
    relances = {index: connectors_in(text) for index, text in enumerate(texts) if connectors_in(text)}
    keys = {index: scene.emphasis for index, scene in enumerate(parsed.scenes) if scene.emphasis}
    questions = [index for index, text in enumerate(texts) if "?" in text]
    lines = ["", f"Relances : {sum(len(v) for v in relances.values())} (scènes {', '.join(map(str, relances)) or '-'})"]
    lines.append(f"Questions : {len(questions)} (scènes {', '.join(map(str, questions)) or '-'})")
    lines.append(
        f"Mots clés : {len(keys)}/{len(texts)} : " + (", ".join(f"{i} « {w} »" for i, w in keys.items()) or "-")
    )
    flagged = rhythm_problems(parsed)
    lines += [f"- rythme : {problem}" for problem in flagged] or ["- rythme : aucun point"]
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prompt", choices=["old", "new"], default="new")
    parser.add_argument("--old-prompt", type=Path, help="Previous prompts/script_system.txt (for --prompt old).")
    parser.add_argument("--out", type=Path, default=Path("eval_scripts.md"))
    parser.add_argument("--compare", action="store_true", help="Both prompts side by side, blind (#359).")
    args = parser.parse_args()

    settings = load_settings()
    llm = LLMClient(settings)
    if args.compare:
        if args.old_prompt is None:
            print("Indiquez --old-prompt avec l'ancien prompts/script_system.txt.", file=sys.stderr)
            return 2
        compare(settings, llm, args.old_prompt.read_text(encoding="utf-8"), args.out)
        print(f"Rapport écrit dans {args.out}")
        return 0
    old_prompt: str | None = None
    if args.prompt == "old":
        if args.old_prompt is None:
            print("Indiquez --old-prompt avec l'ancien prompts/script_system.txt.", file=sys.stderr)
            return 2
        old_prompt = args.old_prompt.read_text(encoding="utf-8")

    class Generator(ScriptGenerator):
        @staticmethod
        def _load_system_prompt() -> str:
            return old_prompt if old_prompt is not None else ScriptGenerator._load_system_prompt()

    generator = Generator(settings, llm=llm)
    reviewer = ScriptReviewer(settings, llm)

    lines = [f"# Évaluation des scripts ({args.prompt})", ""]
    work = Path("eval_work")
    work.mkdir(exist_ok=True)
    for index, subject in enumerate(SUBJECTS):
        script = generator.generate(subject, work / f"{index}" / "script.json")
        review = reviewer.review(script)
        lines += [f"## {subject}", "", f"Lecture : {review.summary}", ""]
        lines += [f"{i}. {text}" for i, text in enumerate(spoken_texts(script))]
        lines += ["", f"Points relevés : {len(review.issues)}"]
        lines += [f"- scène {issue.scene} ({issue.kind}) : {issue.explanation}" for issue in review.issues]
        lines += _rhythm_report(script)
        lines.append("")
    args.out.write_text("\n".join(lines), encoding="utf-8")
    print(f"Rapport écrit dans {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
