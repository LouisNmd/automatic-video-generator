"""What ``video-gen status`` and the validation pause say about a run."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core import run_state as rs
from ..core.config import Settings, data_root
from ..core.run_lock import is_locked
from ..core.run_state import RunState
from ..core.timeline import Timeline
from . import validation
from .review import clips_estimate, validation_checklist

_STATE_NAMES = {
    "validated": "validée",
    "to_validate": "à valider",
    "stale": "à revalider",
    "running": "en cours",
    "failed": "en échec",
    "ready": "prête",
    "locked": "verrouillée",
    "skipped": "sans objet",
}


def status_data(settings: Settings, run_dir: Path) -> dict[str, Any]:
    """Full state of a run, as plain data; paths are relative to the run folder, except ``path``."""
    run_dir = run_dir.resolve()
    state = RunState.load(run_dir)

    estimate = clips_estimate(run_dir, settings) if settings.clips.enabled else None
    return {
        "run": run_dir.name,
        "path": str(run_dir),
        "locked": is_locked(run_dir),
        **state.model_dump(mode="json"),
        "files": {name: (run_dir / name).exists() for name in (rs.SCRIPT, rs.VOICE, rs.CAPTIONS, rs.FINAL)},
        "checklist": [item.model_dump() for item in validation_checklist(run_dir, settings)],
        "clips_estimate": estimate.model_dump() if estimate else None,
        "stages": [view.model_dump() for view in validation.stage_states(run_dir, settings)],
        "data_dir": str(data_root()),
        "settings_source": settings.source,
        "settings_from_app": list(settings.from_app),
    }


def status_text(settings: Settings, run_dir: Path) -> str:
    """A readable summary of a run."""
    run_dir = run_dir.resolve()
    state = RunState.load(run_dir)
    lines = [f"Run    : {run_dir}", f"Sujet  : {state.topic}"]
    if state.brief:
        lines.append(f"Angle  : {state.brief}")
    if state.angle:
        lines.append(f"Angle  : {state.angle}")
    if state.context:
        lines.append(f"Contexte : {state.context}")
    lines.append("")
    for name in rs.STEPS:
        record = state.steps.get(name)
        if record is None:
            continue
        line = f"  {name:<9} {record.status:<8}"
        if record.detail:
            line += f" {record.detail}"
        if record.error:
            line += f" — erreur : {record.error}"
        lines.append(line)
    for platform, publication in state.published.items():
        lines.append(f"  publié    {platform:<9} {publication.at} {publication.url or publication.status}")
    lines += ["", "Étapes (comme dans l'application) :"]
    for view in validation.stage_states(run_dir, settings):
        name = "faite" if view.auto else _STATE_NAMES.get(view.status, view.status)
        line = f"  {view.label:<13} {name:<12}"
        if view.auto:
            line += " (fait automatiquement, non relu)"
        elif view.validated_at and view.status in ("validated", "stale"):
            line += f" validée le {view.validated_at[:10]}"
        if view.forced:
            line += " (validée de force)"
        note = view.stale_reason or view.error
        lines.append((line + (f" — {note}" if note else "")).rstrip())
    lines += ["", f"Dossier de données : {data_root()}"]
    if settings.source:
        lines.append(f"Réglages : {settings.source}")
    if settings.from_app:
        lines.append(f"Réglage pris dans settings.json : {', '.join(settings.from_app)}")
    return "\n".join(lines)


def print_validation_checklist(settings: Settings, run_dir: Path, timeline: Timeline) -> None:
    """What to check before the clips and the montage, on the terminal."""
    print("\n" + "=" * 60)
    print("VALIDATION HUMAINE REQUISE")
    print("=" * 60)
    print(f"Dossier : {run_dir}")
    print(f"Durée   : {timeline.duration:.1f}s ({len(timeline.scenes)} scènes, voix {timeline.voice_engine})")
    print("Vérifiez :")
    for n, item in enumerate(validation_checklist(run_dir, settings), 1):
        print(f"  {n}. {item.label}")
        if item.detail:
            print(f"     {item.detail}")
    print("\nPour corriger :")
    print("  - modifiez script.json (texte, shot ou look) : seules les scènes modifiées seront refaites")
    print("  - remplacez une image à la main : visuals/scene_03.png, ou un personnage : visuals/cast/ID.png")
    print("  - supprimez visuals/cast/ID.png pour redessiner un personnage et tous ses plans")
    print(f"  - video-gen regenerate {run_dir} voice --scene 3   (ou visuals, captions, script)")
    print("\nUne fois validé, lancez :")
    print(f"  video-gen assemble {run_dir}")
    estimate = clips_estimate(run_dir, settings, timeline=timeline) if settings.clips.enabled else None
    if estimate is not None:
        print(
            f"  (anime d'abord les {estimate.scenes} images clés avec {estimate.model} "
            f"via {estimate.provider} : "
            f"{estimate.seconds} s, ~{estimate.dollars:.2f} $ ; video-gen animate pour les clips seuls)"
        )
    print("=" * 60 + "\n")
