"""Evaluate the hook judge on hooks Louis already judged (ticket #188). PAYING: never run by the tests or the CI.

Run it by hand, with a real ``ANTHROPIC_API_KEY`` (about 0.40 $)::

    python scripts/eval_hooks.py --out eval_hooks.md

For each of the hooks below, with a short summary of its story, the judge (the « viewer » reading, then the
« author » check) says whether the hook would be kept or refused and why. The report then compares the three
**published** hooks pairwise, in both orders, to see where the judge puts the one that kept 44.2 % of the viewers.

What is expected: the hooks Louis found good, best or excellent pass the refusals (except the country name of the
last one), the ones he refused do not, and the Zanzibar war is ranked last of the three published hooks. The gap
between the two others is too small to be a test.

**These judged sentences must never enter a prompt** (neither in ``hook_engine.py`` nor in
``prompts/``): otherwise this evaluation proves nothing. A test checks it.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from video_pipeline.config import load_settings
from video_pipeline.hook_engine import (
    AuthorCheck,
    Form,
    HookEngine,
    HookEntry,
    ViewerReading,
    author_problems,
    pick_finalists,
    viewer_problems,
)
from video_pipeline.script_models import Shot, Staging

STORIES = {
    "Zanzibar": (
        "Le 27 août 1896, à Zanzibar, un sultan meurt. Son cousin prend le palais ; la marine britannique exige son "
        "départ. À 9 h, elle ouvre le feu sur le palais. Trente-huit minutes plus tard, c'est fini, le sultan "
        "s'enfuit : la guerre est la plus courte de l'histoire."
    ),
    "Pline": (
        "En 79, le Vésuve entre en éruption. Pline l'Ancien, chef de la flotte romaine, part en bateau vers la côte "
        "pour secourir des habitants et observer le phénomène ; les cendres l'empêchent d'accoster, il meurt."
    ),
    "Ératosthène": (
        "Vers 240 av. J.-C., Ératosthène apprend qu'à midi, un jour par an, le soleil éclaire le fond d'un puits à "
        "Syène. Le même jour, à Alexandrie, un bâton projette une ombre. L'angle et la distance lui donnent la "
        "circonférence de la Terre."
    ),
    "Newton": (
        "En 1666, Isaac Newton ferme ses volets et y perce un trou. Un rayon de soleil traverse un prisme de verre et "
        "s'étale en bandes de couleur sur le mur. Avec un second prisme, il montre que ces couleurs sont déjà dans la "
        "lumière blanche."
    ),
}

# (story, hook, Louis's opinion). Louis's own words, not the model's.
JUDGED = [
    ("Zanzibar", "Il ne croit pas qu'ils vont tirer.", "refusée : sujets non identifiables"),
    ("Zanzibar", "Cette guerre a duré moins d'une heure.", "réserve : trop d'indice sur la conclusion"),
    ("Zanzibar", "Le matin, un sultan. L'après-midi, un autre.", "réserve : trop vague"),
    ("Pline", "Ils s'attachent des oreillers sur la tête.", "bonne, si le détail est dans l'histoire"),
    ("Pline", "Tout le monde fuit. Lui fonce vers le volcan.", "bonne"),
    ("Pline", "Son pilote veut faire demi-tour. Il refuse.", "meilleure des trois"),
    ("Ératosthène", "Un bâton et une ombre. Il mesure la Terre.", "réserve : dénouement annoncé"),
    ("Ératosthène", "Il mesure la Terre sans quitter l'Égypte.", "excellente, sauf le nom de pays"),
    ("Ératosthène", "Une fois par an, l'ombre disparaît de ce puits.", "refusée : mystère trop faible"),
    ("Newton", "D'où viennent les couleurs qui sortent d'un morceau de verre ?", "refusée : question de cours"),
    ("Newton", "Qu'est-ce qui a poussé Newton à percer ses volets ?", "bonne"),
]
PUBLISHED = [
    ("Pourquoi ce savant a-t-il foncé vers un volcan en éruption ?", "67,9 %"),
    ("Comment mesurer la terre entière avec une simple ombre ?", "63,4 %"),
    ("Une guerre entière plus courte qu'un épisode de série", "44,2 %"),
]


def _entry(n: int, text: str) -> HookEntry:
    """No image is known for these sentences: the judge reads them with a neutral, empty description."""
    shot = Shot(frame="(image non précisée)", motion="(non précisé)", characters=[], camera="static", light="")
    staging = Staging(
        subject="character", action="none", framing="medium", trigger="x", decor="", decor_id="x", object="", target=""
    )
    form: Form = "question" if text.endswith("?") else "statement"
    return HookEntry(id=n, text=text, family="current", form=form, shot=shot, staging=staging)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", type=Path, default=Path("eval_hooks.md"))
    args = parser.parse_args()
    settings = load_settings()
    engine = HookEngine(settings)
    lines = ["# Évaluation du juge d'accroche", ""]
    for n, (story, text, opinion) in enumerate(JUDGED):
        entry = _entry(n, text)
        viewer: ViewerReading = engine.read_as_viewer(entry)
        entry.viewer = viewer
        refusals = viewer_problems(viewer)
        lines += [f"## {story} : « {text} »", f"Avis de Louis : {opinion}", "", f"Histoire : {STORIES[story]}", ""]
        lines.append(f"Spectateur : {viewer.question or '(aucune question)'} | fin imaginée : {viewer.imagined_ending}")
        lines.append(f"Refus du spectateur : {refusals or 'aucun'}")
        author: AuthorCheck = engine.llm.parse(
            "Tu es l'auteur de cette vidéo. Compare l'accroche et ce que comprend le spectateur avec l'histoire.",
            f"Histoire : {STORIES[story]}\nAccroche : {text}\nFin imaginée : {viewer.imagined_ending}\n"
            f"Image seule : {viewer.guess_from_image_alone}",
            AuthorCheck,
            model=settings.hook.model,
        )
        lines += [f"Refus de l'auteur : {author_problems(author, entry.form) or 'aucun'}", ""]
    points = {i: 0 for i in range(len(PUBLISHED))}
    entries = [_entry(i, text) for i, (text, _) in enumerate(PUBLISHED)]
    for i, a in enumerate(entries):
        for b in entries[i + 1 :]:
            for first, second in ((a, b), (b, a)):
                points[(first if engine.compare(first, second) == "A" else second).id] += 1
    lines += ["## Les trois accroches publiées", ""]
    for i, (text, stayed) in enumerate(PUBLISHED):
        lines.append(f"- {text} — restés : {stayed} — points du juge : {points[i]}")
    ranked = pick_finalists(sorted(entries, key=lambda e: (-points[e.id], e.id)))
    lines += ["", f"Dernière selon le juge : {ranked[-1].text}", "(attendu : la guerre de Zanzibar)"]
    args.out.write_text("\n".join(lines), encoding="utf-8")
    print(f"Rapport écrit dans {args.out}", file=sys.stderr)


if __name__ == "__main__":
    main()
