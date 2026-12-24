"""A list of 8 themes by the new engine beside a list by the old one (#438). PAYING: never run by tests or CI.

Run it by hand, with a real ``ANTHROPIC_API_KEY`` (about 0.10 $)::

    python scripts/eval_themes.py --out eval_themes.md

The videos of the working folder are not read, and nothing is kept there. The cost written at the end is the one
recorded for these calls. Themes Louis judges badly written belong here, **never in a prompt**.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

from pydantic import BaseModel

from video_pipeline.connectors.claude import LLMClient
from video_pipeline.core.config import load_settings
from video_pipeline.engines.themes.theme_suggester import ThemeSuggester

COUNT = 8
# The engine of 1.8.0 (its instructions word for word, its request shortened), for the comparison only.
OLD_MODEL = "claude-haiku-5-5"
OLD_SYSTEM = (
    "Tu es un expert en anecdotes historiques surprenantes et virales. "
    "Tu proposes des idées de thèmes pour des vidéos courtes faceless (TikTok / Shorts / Reels) en français. "
    "Chaque thème doit être insolite, bien documenté (pas de légende présentée comme un fait) "
    "et avoir un fort potentiel de hook. "
    "Le public est adolescent et adulte : aucun thème ni ton visant les jeunes enfants "
    "(comptines, histoires pour petits, personnages pour enfants). "
    "Pour chaque thème, indique l'émotion qu'il peut provoquer "
    "(émerveillement, surprise ou tension) : pas de colère fabriquée, pas de sujet d'actualité ou politique "
    "traité pour indigner."
)


class OldTheme(BaseModel):
    title: str
    hook: str
    angle: str


class OldList(BaseModel):
    themes: list[OldTheme]


def evaluate() -> str:
    settings = load_settings()
    low, high = settings.project.target_duration_seconds
    with tempfile.TemporaryDirectory() as tmp:
        settings.output_dir = Path(tmp) / "output"
        llm = LLMClient(settings)
        user = (
            f"Propose {COUNT} thèmes originaux de faits historiques insolites, à raconter en {low} à {high} secondes."
        )
        old = llm.parse(OLD_SYSTEM, user, OldList, model=OLD_MODEL)
        new = ThemeSuggester(settings, llm).suggest(COUNT)
    lines = ["# Thèmes : ancien moteur et nouveau", "", f"## Ancien ({OLD_MODEL})", ""]
    lines += [f"- **{t.title}** : {t.hook} {t.angle}" for t in old.themes]
    lines += ["", f"## Nouveau ({settings.llm.suggest_model}){'' if new.reviewed else ', non relus'}", ""]
    for t in new.themes:
        lines += [f"### {t.title}", f"- Sujet : {t.subject}", f"- Angle : {t.angle}", f"- Contexte : {t.context}", ""]
    lines += ["Coût : voir la page « Coûts » ou `costs.jsonl` (les derniers appels)."]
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
