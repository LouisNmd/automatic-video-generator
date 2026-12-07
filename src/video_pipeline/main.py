"""CLI entry point for the video pipeline."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from loguru import logger

from .config import load_settings
from .pipeline import Pipeline
from .utils import setup_logging


def main() -> None:
    parser = argparse.ArgumentParser(description="Pipeline de génération de vidéos faceless")
    sub = parser.add_subparsers(dest="command", required=True)

    gen = sub.add_parser("generate", help="Générer les assets (script, voix, visuels, sous-titres)")
    gen.add_argument("topic", help="Sujet du fait historique insolite")

    asm = sub.add_parser("assemble", help="Assembler la vidéo finale après validation")
    asm.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")

    args = parser.parse_args()

    settings = load_settings()
    setup_logging()

    pipeline = Pipeline(settings)

    try:
        if args.command == "generate":
            pipeline.generate_assets(args.topic)
        elif args.command == "assemble":
            pipeline.assemble(args.run_dir)
    except Exception as e:
        logger.exception(f"Pipeline failed: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
