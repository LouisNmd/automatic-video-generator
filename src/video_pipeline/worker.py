"""``video-gen worker``: the engine driven by a program (the app) instead of a person.

``video-gen worker [--settings-json PATH] COMMAND ARGS…`` runs the same
commands as the CLI, but writes **one JSON object per line** on the standard
output and nothing else: the progress events of :mod:`.events`, the log
messages (``log`` events), then one final event:

- ``{"type": "result", "ok": true, "command": …, "run": …, "path": …, "data": …}``;
- ``{"type": "error", "ok": false, "command": …, "kind": …, "message": …}``, exit code 1
  (``kind`` is the exception class, e.g. ``FactCheckBlocked`` or ``RunLockedError``).

Anything the commands print for a person goes to the standard error instead.
``publish`` requires ``--yes``: the confirmation is made by the app, never
skipped silently.

With ``--settings-json``, the engine runs in app mode: settings come only
from that file and API keys only from this process's environment
(``.env`` and ``config/settings.yaml`` are ignored). Keys never appear in an
event, a log line or a command-line argument.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
from pathlib import Path
from typing import IO, Any

from loguru import logger

from . import events
from .config import SECRET_FIELDS, Settings, load_settings
from .utils import setup_logging


class _JSONLines:
    """Writes events as JSON lines to the stream that was stdout when the worker started."""

    def __init__(self, stream: IO[str]) -> None:
        self.stream = stream
        self.secrets: list[str] = []

    def __call__(self, event: events.Event) -> None:
        line = json.dumps(event, ensure_ascii=False, default=str)
        for secret in self.secrets:
            line = line.replace(secret, "***")
        self.stream.write(line + "\n")
        self.stream.flush()


def _secrets(settings: Settings) -> list[str]:
    values = [str(getattr(settings, name, "") or "") for name in SECRET_FIELDS]
    return [value for value in values if len(value) >= 8]


def _jsonable(value: Any) -> Any:
    if isinstance(value, Path):
        return str(value)
    return value


def run_worker(argv: list[str], settings_json: Path | None = None) -> int:
    """Run one command in machine mode; return the process exit code."""
    from .main import build_parser, run_command

    out = _JSONLines(sys.stdout)
    command = argv[0] if argv else ""

    def fail(kind: str, message: str) -> int:
        out(
            {
                "type": "error",
                "at": events.timestamp(),
                "ok": False,
                "command": command,
                "kind": kind,
                "message": message,
            }
        )
        return 1

    if settings_json is not None:
        # App mode for this process and every module that checks it (error messages, settings).
        os.environ["VIDEO_GEN_APP"] = "1"
    try:
        settings = load_settings(settings_json=settings_json) if settings_json is not None else load_settings()
    except Exception as e:
        return fail(type(e).__name__, f"Réglages invalides : {e}")
    out.secrets = _secrets(settings)

    try:
        args = build_parser().parse_args(argv)
    except SystemExit:
        return fail("UsageError", f"Commande invalide pour le worker : {' '.join(argv) or '(vide)'}")
    if args.command == "worker":
        return fail("UsageError", "worker ne peut pas lancer worker")
    if args.command == "publish" and not args.yes:
        return fail("ConfirmationRequired", "publish en mode worker exige --yes (confirmation faite par l'application)")

    setup_logging(settings.log_level)

    def forward_log(message: Any) -> None:
        record = message.record
        events.emit("log", level=record["level"].name, message=record["message"])

    sink = logger.add(forward_log, level="INFO", format="{message}")

    def refuse(*_: Any) -> bool:
        return False

    try:
        with events.listening(out), contextlib.redirect_stdout(sys.stderr):
            result = run_command(args, settings, confirm=refuse, on_event=out)
    except Exception as e:
        logger.remove(sink)
        logger.opt(exception=settings.log_level.upper() == "DEBUG").debug(f"worker : {e}")
        return fail(type(e).__name__, str(e))
    logger.remove(sink)

    final: dict[str, Any] = {"type": "result", "at": events.timestamp(), "ok": True, "command": args.command}
    if getattr(args, "until", None):
        # The stage this run stopped after, so the app knows what was just made.
        final["until"] = args.until
    if isinstance(result, Path):
        final |= {"run": result.parent.name if result.is_file() else result.name, "path": str(result)}
    elif result is not None:
        final["data"] = _jsonable(result)
    out(final)
    return 0
