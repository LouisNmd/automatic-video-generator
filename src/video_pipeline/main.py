"""CLI entry point for the video pipeline."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from loguru import logger

from .config import load_settings
from .pipeline import Pipeline
from .theme_suggester import ThemeSuggester
from .utils import setup_logging


def main() -> None:
    parser = argparse.ArgumentParser(description="Pipeline de génération de vidéos faceless")
    sub = parser.add_subparsers(dest="command", required=True)

    gen = sub.add_parser("generate", help="Générer les assets (script, voix, visuels, sous-titres)")
    gen.add_argument("topic", help="Sujet du fait historique insolite")

    asm = sub.add_parser("assemble", help="Assembler la vidéo finale après validation")
    asm.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")

    sug = sub.add_parser("suggest", help="Suggérer des thèmes de faits historiques insolites")
    sug.add_argument("-n", "--count", type=int, default=10, help="Nombre de thèmes à suggérer (défaut: 10)")
    sug.add_argument("-s", "--seed", type=str, default=None, help="Direction ou mot-clé pour orienter les suggestions")
    sug.add_argument("--json", action="store_true", help="Sortie en JSON brut")

    args = parser.parse_args()

    settings = load_settings()
    setup_logging(settings.log_level)

    try:
        if args.command == "generate":
            pipeline = Pipeline(settings)
            pipeline.generate_assets(args.topic)
        elif args.command == "assemble":
            pipeline = Pipeline(settings)
            pipeline.assemble(args.run_dir)
        elif args.command == "suggest":
            suggester = ThemeSuggester(settings)
            themes = suggester.suggest(count=args.count, seed=args.seed)
            if args.json:
                print(json.dumps({"themes": themes}, ensure_ascii=False, indent=2))
            else:
                print(f"\n{len(themes)} thèmes suggérés :\n")
                for i, t in enumerate(themes, 1):
                    print(f"{i}. {t.get('title', 'Sans titre')}")
                    print(f"   Hook  : {t.get('hook', '')}")
                    print(f"   Angle : {t.get('angle', '')}\n")
    except Exception as e:
        logger.exception(f"Pipeline failed: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
