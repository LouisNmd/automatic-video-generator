"""Evaluate the two judges of the title engine on pairs Louis already judged (#425). PAYING: never run by tests or CI.

Run it by hand, with a real ``ANTHROPIC_API_KEY`` (a few cents)::

    python scripts/eval_titles.py --out eval_titles.md

The cold reader gets the pairs alone; the author judge gets them with the story. The report compares each half of a
pair with Louis's verdict and lists the disagreements.

**These pairs must never enter a prompt** (neither in ``title_engine.py`` nor in ``prompts/``): otherwise this
evaluation proves nothing. A test checks it.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from video_pipeline.connectors.claude import LLMClient
from video_pipeline.core.config import load_settings
from video_pipeline.engines.titles.title_engine import (
    AUTHOR_SYSTEM,
    READER_SYSTEM,
    Candidate,
    ColdBatch,
    VerdictBatch,
    read_faults,
    reader_prompt,
)

STORIES = {
    "Darwin": (
        "En 1862, Charles Darwin reçoit une orchidée de Madagascar dont le nectar est au fond d'un éperon de près de "
        "trente centimètres. Il annonce qu'un papillon doit avoir une trompe assez longue pour l'atteindre. Personne "
        "ne le connaît. En 1903, on le décrit enfin."
    ),
    "Newton": (
        "En 1666, Isaac Newton ferme ses volets et y perce un trou. Un rayon de soleil traverse un prisme de verre. "
        "Il attend une tache ronde, mais voit sur le mur une bande de couleurs cinq fois plus longue que large. Les "
        "savants pensaient que le verre colorait la lumière. Avec un second prisme, il montre que ces couleurs sont "
        "déjà dans la lumière blanche."
    ),
    "Anticythère": (
        "En 1901, des plongeurs remontent d'une épave grecque des statues et un bloc de bronze rouillé, pris pour un "
        "débris. Il se fend et laisse voir des engrenages. On en compte 82 fragments. Vieux de plus de 2 000 ans, ce "
        "mécanisme calculait les mouvements du ciel."
    ),
}

# (story, title, thumbnail, Louis accepts the title, Louis accepts the thumbnail). Louis's verdicts, not the model's.
PAIRS: list[tuple[str, str, str, bool, bool]] = [
    ("Newton", "Les savants accusaient le verre", "Ils avaient tort", False, True),
    ("Newton", "Le rayon qui a surpris Newton", "Il attendait un rond", True, False),
    ("Newton", "Newton attendait un rond, il a eu ça", "5 fois trop long", False, False),
    ("Anticythère", "Ils ont pris ce trésor pour un débris", "82 fragments", True, True),
    ("Anticythère", "Ce débris cachait des engrenages", "2 000 ans", True, False),
    ("Darwin", "Si cette fleur existe, cet insecte aussi", "Le pari de Darwin", True, True),
]


def evaluate() -> str:
    settings = load_settings()
    llm = LLMClient(settings)
    model = settings.titles.model
    candidates = [
        (i, Candidate(title=title, thumbnail=thumb, angle="consequence", scene=0, passage=""))
        for i, (_, title, thumb, _, _) in enumerate(PAIRS)
    ]
    cold = llm.parse(READER_SYSTEM, reader_prompt(candidates), ColdBatch, model=model)
    readings = {r.id: r for r in cold.readings}
    lines = ["# Juges des titres contre les verdicts de Louis", "", f"Modèle : {model}", ""]
    disagreements = 0
    for story, text in STORIES.items():
        theirs = [(i, c) for i, c in candidates if PAIRS[i][0] == story]
        user = f"Récit (voix) :\n{text}\n\nPaires :\n{reader_prompt(theirs)}"
        verdicts = {v.id: v for v in llm.parse(AUTHOR_SYSTEM, user, VerdictBatch, model=model).verdicts}
        for i, c in theirs:
            _, _, _, title_ok, thumb_ok = PAIRS[i]
            reading, verdict = readings.get(i), verdicts.get(i)
            faults = read_faults(c, reading) if reading else (None, None)
            # A doubt counts as a « no » here: the pair is still proposed, but after the others.
            title_kept, thumb_kept = (reading is not None and fault is None for fault in faults)
            said = [
                f"{half} : {fault.reason}" for half, fault in zip(("titre", "miniature"), faults, strict=True) if fault
            ]
            problems = said if reading else ["non jugée"]
            kept = verdict is not None and verdict.keep
            ours = (title_kept and kept, thumb_kept and kept)
            agree = ours == (title_ok, thumb_ok)
            disagreements += not agree
            lines += [
                f"## {c.title} / {c.thumbnail}",
                f"- Louis : titre {'oui' if title_ok else 'non'}, miniature {'oui' if thumb_ok else 'non'}",
                f"- Juges : titre {'oui' if ours[0] else 'non'}, miniature {'oui' if ours[1] else 'non'}"
                + ("" if agree else " **(désaccord)**"),
                f"- Lecteur : {' ; '.join(problems) or 'rien à redire'}",
                f"- Auteur : {'gardée' if kept else 'écartée'} {verdict.reason if verdict else ''}",
                "",
            ]
    lines.insert(3, f"Désaccords : {disagreements} sur {len(PAIRS)}")
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, help="Écrire le rapport dans ce fichier")
    args = parser.parse_args()
    report = evaluate()
    if args.out:
        args.out.write_text(report, encoding="utf-8")
    sys.stdout.write(report)


if __name__ == "__main__":
    main()
