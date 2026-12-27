"""The commands of video-gen: the parser, what each one runs and what it prints."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from loguru import logger

from ...core import events
from ...core.config import Settings, load_settings
from ...core.logs import setup_logging
from ...core.tools import FFMPEG_HELP, missing_tools
from ...workflow.pipeline import Pipeline
from . import media, production, tools, writing
from .output import print_result

#: Commands that change a run (they take its lock and need ffmpeg).
RUN_COMMANDS = ("generate", "auto", "resume", "regenerate", "animate", "assemble", "preview", "layers", "ambience")

#: Commands that need no pipeline.
STANDALONE: dict[str, Callable[[argparse.Namespace, Settings], Any]] = {
    "suggest": tools.run_suggest,
    "check": tools.run_check,
    "motion-check": tools.run_motion_check,
    "voices": media.run_voices,
    "music": media.run_music,
}

#: The others, which work on runs.
WITH_PIPELINE: dict[str, Callable[[argparse.Namespace, Settings, Pipeline], Any]] = {
    "generate": production.run_generate,
    "auto": production.run_auto,
    "resume": production.run_resume,
    "validate": production.run_validate,
    "review": writing.run_review,
    "archive-queries": writing.run_archive_queries,
    "proofread": writing.run_proofread,
    "hook": writing.run_hook,
    "thumbnail": writing.run_thumbnail,
    "titles": writing.run_titles,
    "shots": writing.run_shots,
    "diagram": writing.run_diagram,
    "regenerate": production.run_regenerate,
    "animate": production.run_animate,
    "assemble": production.run_assemble,
    "preview": production.run_preview,
    "ambience": media.run_ambience,
    "layers": media.run_layers,
    "bug-report": tools.run_bug_report,
    "status": tools.run_status,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="video-gen", description="Pipeline de génération de vidéos faceless")
    sub = parser.add_subparsers(dest="command", required=True)
    # The order is the one of ``video-gen --help``.
    production.add_generate(sub)
    production.add_auto(sub)
    production.add_resume(sub)
    production.add_regenerate(sub)
    production.add_animate(sub)
    production.add_assemble(sub)
    production.add_preview(sub)
    media.add_ambience(sub)
    media.add_layers(sub)
    production.add_validate(sub)
    writing.add_review(sub)
    writing.add_archive_queries(sub)
    writing.add_proofread(sub)
    writing.add_hook(sub)
    writing.add_titles(sub)
    writing.add_diagram(sub)
    writing.add_shots(sub)
    writing.add_thumbnail(sub)
    tools.add_status(sub)
    tools.add_bug_report(sub)
    tools.add_app(sub)
    tools.add_worker(sub)
    tools.add_check(sub)
    tools.add_motion_check(sub)
    media.add_voices(sub)
    media.add_music(sub)
    tools.add_suggest(sub)
    return parser


def run_command(
    args: argparse.Namespace,
    settings: Settings,
    on_event: events.Listener | None = None,
) -> Any:
    """Run one parsed command and return its result as data (shared by the CLI and the worker).

    Returns:
        the run folder for the run commands, the themes for ``suggest``, the
        status (text, or a dict with ``--json``), the report of ``check``…
    """
    if args.command in STANDALONE:
        return STANDALONE[args.command](args, settings)
    if args.command in RUN_COMMANDS and missing_tools():
        raise RuntimeError(FFMPEG_HELP)
    pipeline = Pipeline(settings, on_event=on_event)
    handler = WITH_PIPELINE.get(args.command)
    if handler is None:
        raise ValueError(f"Commande inconnue : {args.command}")
    return handler(args, settings, pipeline)


def dispatch(
    argv: list[str] | None,
    open_window: Callable[[bool, bool, int], None],
    run_worker: Callable[[list[str], Path | None], int],
) -> None:
    """Parse a command line and run it.

    The window and the worker are passed in: they import this module, which must not import them back.
    """
    args = build_parser().parse_args(argv)
    if args.command == "worker":
        sys.exit(run_worker(args.args, args.settings_json))
    if args.command == "app":
        try:
            open_window(args.browser, args.headless, args.port)
        except ImportError as e:
            sys.exit(f'Dépendances de l\'application absentes ({e.name}) : pip install -e ".[app]"')
        return
    settings = load_settings()
    setup_logging(settings.log_level)
    try:
        result = run_command(args, settings)
        print_result(args, result)
    except Exception as e:
        logger.opt(exception=settings.log_level.upper() == "DEBUG").error(f"Échec : {e}")
        sys.exit(1)
