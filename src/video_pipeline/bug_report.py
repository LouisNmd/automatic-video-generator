"""A bug report ready to paste in a ticket, built from what is already on disk (#264).

Reads only: no network, nothing written in the video. The whole text goes through :func:`redact.redact` last.
The server builds it; the front shows it and copies it.
"""

from __future__ import annotations

import contextlib
import json
import os
import platform
import subprocess
from collections.abc import Iterable
from dataclasses import dataclass, field
from importlib import metadata
from pathlib import Path
from typing import Any

from . import __version__, costs, task_log
from . import run_state as rs
from .config import Settings, data_root
from .redact import redact
from .scene2d_choices import load_choices, resolved_mode
from .tools import ffmpeg

__all__ = ["MAX_CHARS", "BugReport", "build_report"]

#: A GitHub ticket takes 65 536 characters.
MAX_CHARS = 30_000
LOG_LINES = 150
LINE_CHARS = 300
ERROR_CHARS = 800
_STATES = {
    "validated": "validée",
    "to_validate": "à valider",
    "stale": "à revalider",
    "running": "en cours",
    "failed": "en échec",
    "ready": "prête",
    "locked": "verrouillée",
    "skipped": "sans objet",
}
_MODES = {"2d": "moteur 2D", "clip": "clip IA", "still": "image fixe"}


@dataclass
class BugReport:
    title: str
    text: str
    #: What was left out to stay under :data:`MAX_CHARS`, in French.
    omitted: list[str] = field(default_factory=list)
    size: int = 0


def build_report(
    settings: Settings,
    run_dir: Path | None = None,
    *,
    scene: int | None = None,
    note: str = "",
    keys_set: dict[str, bool] | None = None,
    secrets: Iterable[str] = (),
    workdir: Path | None = None,
    tasks: list[dict[str, Any]] | None = None,
    mode: str = "CLI",
    update_log: list[str] | None = None,
) -> BugReport:
    """The report of one video (``run_dir``), or of the app alone.

    Args:
        scene: the scene shown (0-based), the only one whose text is written.
        tasks: tasks to report when there is no video (the app's memory).
        secrets: every key value known to the caller, masked wherever it appears.
    """
    workdir = workdir or data_root()
    detail = _detail(run_dir, settings) if run_dir is not None else None
    state = _state(run_dir) if run_dir is not None else None
    records = task_log.read(run_dir) if run_dir is not None else list(tasks or [])
    errors = _errors(state, records)
    first = errors[0] if errors else None
    where = f"{first[1]} : {first[2].splitlines()[0]}" if first else "problème observé"
    title = redact(f"[{where.split(' : ')[0]}] {where.split(' : ', 1)[-1]}"[:120], secrets, workdir)

    head = [f"# {title}", ""]
    if note.strip():
        head += ["## Ce que j'ai observé", "", note.strip()[:4000], ""]
    head += ["## Contexte", "", *_context(settings, keys_set, mode), ""]
    if run_dir is not None:
        head += ["## Vidéo", "", *_video(run_dir, state, detail, scene), ""]
    head += ["## Erreurs", ""]
    head += [f"- {at} · {name} : {message[:ERROR_CHARS]}" for at, name, message in errors[:20]] or ["Aucune."]
    for alert in sorted(detail.quality if detail else [], key=lambda a: a.level != "blocking"):
        at_scene = f", scène {alert.scene + 1}" if alert.scene is not None else ""
        head.append(f"- alerte {alert.level} ({alert.stage}{at_scene}) : {alert.message}")

    middle = [] if run_dir is None else ["", *_layers(run_dir), *_costs(run_dir)]
    events = [
        f"- {r.get('label')} ({r.get('status')}) : " + json.dumps(r.get("last_events"), ensure_ascii=False)[:600]
        for r in records[-5:]
        if r.get("last_events")
    ]
    log = _log(workdir, state.created_at if state else None)

    kept, with_events = min(len(log), LOG_LINES), True
    while True:
        omitted: list[str] = []
        if len(log) > kept:
            omitted.append(f"{len(log) - kept} lignes de journal omises")
        if events and not with_events:
            omitted.append("derniers événements des tâches omis")
        parts = [*head, *middle]
        if events and with_events:
            parts += ["", "## Derniers événements des tâches", "", *events]
        parts += ["", "## Journal (WARNING et plus, toutes vidéos confondues)", "", "```"]
        parts += log[len(log) - kept :] if kept else ["(vide)" if not log else "(omis)"]
        parts += ["```"]
        if update_log:
            parts += ["", "## Journal des mises à jour de l'app", "", "```", *update_log, "```"]
        if omitted:
            parts += ["", "Omis : " + " ; ".join(omitted) + "."]
        text = redact("\n".join(parts) + "\n", secrets, workdir)
        if len(text) <= MAX_CHARS:
            break
        if kept:
            kept //= 2
        elif with_events and events:
            with_events = False
        else:
            omitted.append("fin du rapport coupée")
            text = text[: MAX_CHARS - 40].rstrip() + "\n\n(rapport coupé : trop long)\n"
            break
    return BugReport(title=title, text=text, omitted=omitted, size=len(text))


def _detail(run_dir: Path, settings: Settings) -> Any:
    from .app.run_detail import build_detail

    try:
        return build_detail(run_dir, settings, None)
    except Exception:  # a broken video is exactly what gets reported
        return None


def _state(run_dir: Path) -> rs.RunState | None:
    try:
        return rs.RunState.load(run_dir)
    except (OSError, ValueError):
        return None


def _errors(state: rs.RunState | None, records: list[dict[str, Any]]) -> list[tuple[str, str, str]]:
    """``(time, step or task, message)``, the most recent first."""
    found: list[tuple[str, str, str]] = []
    for name, step in (state.steps if state else {}).items():
        if step.error:
            found.append((str(getattr(step, "at", "") or ""), f"étape {name}", step.error))
    for record in records:
        error = record.get("error")
        if isinstance(error, dict) and error.get("message"):
            tail = " | ".join(record.get("stderr") or [])[-300:]
            message = f"{error.get('kind')} : {error['message']}" + (f" (sortie : {tail})" if tail else "")
            found.append((str(record.get("ended_at") or ""), f"tâche « {record.get('label')} »", message))
    return sorted(found, reverse=True)


def _first_line(command: list[str]) -> str:
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=10).stdout.splitlines()[0]
    except (OSError, subprocess.SubprocessError, IndexError):
        return "non disponible"


def _version(package: str) -> str:
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return "absent"


def _context(settings: Settings, keys_set: dict[str, bool] | None, mode: str) -> list[str]:
    try:
        memory = f"{os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES') / 2**30:.0f} Go"
    except (OSError, ValueError, AttributeError):
        memory = "inconnue"
    try:
        ffmpeg_line = _first_line([ffmpeg(), "-version"])
    except Exception:
        ffmpeg_line = "introuvable"
    system = f"macOS {platform.mac_ver()[0]}" if platform.mac_ver()[0] else platform.system()
    lines = [
        f"- Application {__version__} ({mode}), {system}, {platform.machine()}, mémoire {memory}",
        f"- {ffmpeg_line}",
        f"- NumPy {_version('numpy')}, OpenCV {_version('opencv-python-headless')}",
        f"- Claude {settings.llm.model}, Gemini {settings.visuals.model} ({settings.visuals.image_size}), "
        f"clips {settings.clips.provider} {settings.clips.model}",
        f"- visuals.max_workers {settings.visuals.max_workers}, assembler.from_segments "
        f"{settings.assembler.from_segments}, project.pacing {settings.project.pacing}",
    ]
    if keys_set:
        lines.append("- Clés : " + ", ".join(f"{k} : {'oui' if v else 'non'}" for k, v in sorted(keys_set.items())))
    return lines


def _video(run_dir: Path, state: rs.RunState | None, detail: Any, scene: int | None) -> list[str]:
    if state is None or detail is None:
        return [f"- Dossier : {run_dir.name}", "- Manifeste ou page de la vidéo : non disponible"]
    lines = [f"- Dossier : {run_dir.name}", f"- Sujet : {state.topic}", f"- Durée : {detail.duration or 'inconnue'}"]
    if state.app_version:
        lines.append(f"- Assemblée avec la version {state.app_version}")
    for stage in detail.stages:
        reason = stage.stale_reason or stage.error
        lines.append(
            f"  - {stage.label} : {_STATES.get(stage.status, stage.status)}" + (f" ({reason})" if reason else "")
        )
    lines += [f"- Problème : {p}" for p in detail.problems]
    shown = next((s for s in detail.scenes if s.index == scene), None)
    if shown is not None:
        raw = {"staging": None}
        with contextlib.suppress(OSError, ValueError, KeyError, IndexError):
            raw = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))["scenes"][shown.index]
        choice = load_choices(run_dir / rs.VISUALS_DIR).scenes.get(str(shown.index))
        mode = _MODES[resolved_mode(raw, choice)]
        parts = ", ".join(f"{name} : {p.status}" for name, p in (shown.states or {}).items())
        lines.append(
            f"- Scène affichée : {shown.index + 1} ({mode}) « {shown.text} »" + (f" [{parts}]" if parts else "")
        )
    return lines


def _layers(run_dir: Path) -> list[str]:
    try:
        index = json.loads((run_dir / rs.VISUALS_DIR / "layers" / "index.json").read_text(encoding="utf-8"))
        entries = [(k, v) for k, v in index["layers"].items() if v.get("refusals")]
    except (OSError, ValueError, KeyError, AttributeError):
        entries = []
    lines = ["## Calques refusés", ""]
    lines += [f"- {k} ({v.get('kind')}) : {' ; '.join(map(str, v['refusals']))[:300]}" for k, v in entries[:20]]
    try:
        journal = (run_dir / rs.VISUALS_DIR / "layers" / "refusals.jsonl").read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        journal = []
    for line in journal[-10:]:
        try:
            record = json.loads(line)
            record.pop("prompt", None)
        except (ValueError, AttributeError):
            continue
        lines.append(f"  - {json.dumps(record, ensure_ascii=False)[:300]}")
    return [*lines, ""] if entries or journal else [*lines, "Aucun.", ""]


def _costs(run_dir: Path) -> list[str]:
    totals: dict[str, float] = {}
    try:
        for entry in costs.load_entries(run_dir / "costs.jsonl"):
            totals[entry.step or "autre"] = totals.get(entry.step or "autre", 0.0) + entry.usd
    except (OSError, ValueError):
        return ["## Coûts", "", "Non disponibles."]
    lines = ["## Coûts", ""]
    lines += [f"- {step} : {usd:.3f} $" for step, usd in sorted(totals.items())]
    return [*lines, f"- Total : {sum(totals.values()):.3f} $"]


def _log(workdir: Path, since: str | None) -> list[str]:
    """The warnings and errors of ``logs/pipeline.log`` since the video was created (the file mixes every video)."""
    try:
        with (workdir / "logs" / "pipeline.log").open(encoding="utf-8", errors="replace") as handle:
            start = (since or "")[:19].replace("T", " ")
            return [
                line.rstrip("\n")[:LINE_CHARS]
                for line in handle
                if any(f"| {level}" in line for level in ("WARNING", "ERROR", "CRITICAL")) and line[:19] >= start
            ]
    except OSError:
        return []
