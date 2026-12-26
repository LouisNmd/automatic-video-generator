"""Compare two versions of the script prompt on a few subjects (ticket #80).

Run it by hand, with a real ``ANTHROPIC_API_KEY`` (about 0.60 $ for the six subjects; ``--subject`` for fewer)::

    python scripts/eval_scripts.py --prompt new --out eval_new.md
    python scripts/eval_scripts.py --prompt old --out eval_old.md

``--prompt old`` needs ``--old-prompt FILE``: the previous ``prompts/script_system.txt`` (for example
``git show main~1:prompts/script_system.txt``). For each subject the report shows the spoken texts and a
« naive viewer » reading (who is who, missing links, unknown words), so the two prompts can be compared
side by side. Nothing here runs in the tests or in the app.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from video_pipeline.connectors.claude import LLMClient
from video_pipeline.core.config import load_settings
from video_pipeline.core.rhythm import connectors_in, rhythm_problems
from video_pipeline.core.script_models import Script
from video_pipeline.core.script_plan import PLAN_LABELS
from video_pipeline.engines.script.script_generator import ScriptGenerator
from video_pipeline.engines.script.script_review import ScriptReviewer, spoken_texts

SUBJECTS = [
    "Le chien brun",
    "Edward VIII et l'abdication de 1936",
    "Le naufrage du Titanic",
    "La peste noire à Marseille",
    "L'incendie de la bibliothèque d'Alexandrie",
    # #502: the story of the judged text (tests/fixtures/orchidee_jugee.md), to read side by side.
    "L'orchidée de Darwin et son papillon",
]


def _plan_report(script: object) -> list[str]:
    """The four ideas of #502 and their scenes, when the script has a plan."""
    plan = Script.model_validate(script).plan
    if plan is None:
        return []
    ideas = [(label, getattr(plan, name)) for name, label in PLAN_LABELS.items()]
    return ["", "Plan :"] + [f"- {label} {idea.scenes} : {idea.sentence}" for label, idea in ideas]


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
    parser.add_argument("--subject", action="append", help="Ce sujet seulement (répétable) : moins cher.")
    parser.add_argument("--out", type=Path, default=Path("eval_scripts.md"))
    args = parser.parse_args()

    settings = load_settings()
    llm = LLMClient(settings)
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
    for index, subject in enumerate(args.subject or SUBJECTS):
        script = generator.generate(subject, work / f"{index}" / "script.json")
        review = reviewer.review(script)
        lines += [f"## {subject}", "", f"Lecture : {review.summary}", ""]
        lines += [f"{i}. {text}" for i, text in enumerate(spoken_texts(script))]
        lines += ["", f"Points relevés : {len(review.issues)}"]
        lines += [f"- scène {issue.scene} ({issue.kind}) : {issue.explanation}" for issue in review.issues]
        lines += _plan_report(script) + _rhythm_report(script)
        lines.append("")
    args.out.write_text("\n".join(lines), encoding="utf-8")
    print(f"Rapport écrit dans {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
