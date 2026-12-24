"""What a drawing run would do, and what it did."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any


@dataclass
class LayersPlan:
    """What :meth:`LayerGenerator.generate` would do, without drawing nor writing anything."""

    #: Drawings to make (each may be asked again once if refused: ``extra`` more at most).
    new: list[str] = field(default_factory=list)
    reused: list[str] = field(default_factory=list)
    #: Drawings dropped by the user: kept, their marks recomputed.
    manual: list[str] = field(default_factory=list)
    #: Scenes the 2D engine cannot draw, with the reason (French).
    unplayable: dict[int, str] = field(default_factory=dict)
    #: Scenes of the plan (those with a description that can be drawn).
    scenes: list[int] = field(default_factory=list)

    @property
    def extra(self) -> int:
        """Drawings a second try could add: none since #275 (one call per drawing), kept for the callers."""
        return 0

    @property
    def per_scene(self) -> float:
        """New drawings per scene, to compare with the ceiling of 3 on average (one call per drawing)."""
        return len(self.new) / len(self.scenes) if self.scenes else 0.0

    def label(self) -> str:
        text = f"{len(self.new)} dessins"
        if self.reused or self.manual:
            text += f" ({len(self.reused) + len(self.manual)} déjà faits)"
        return text


def _numbers(report: LayersReport, layer_id: str) -> str:
    """The displayed numbers (1-based) of the scenes that use a drawing, for the messages."""
    return ", ".join(str(i + 1) for i in report.scenes_of.get(layer_id, [])) or "?"


@dataclass
class LayersReport:
    drawn: list[str] = field(default_factory=list)
    reused: list[str] = field(default_factory=list)
    manual: list[str] = field(default_factory=list)
    #: Drawings refused by the check but kept (id → reasons in French): « Dessins à vérifier » (#275).
    refused: dict[str, list[str]] = field(default_factory=dict)
    #: Drawings that could not be made (id → error).
    failed: dict[str, str] = field(default_factory=dict)
    unplayable: dict[int, str] = field(default_factory=dict)
    composed: list[int] = field(default_factory=list)
    #: Scenes whose still image was kept (dropped by hand) while their layers were registered (#218).
    kept_stills: list[int] = field(default_factory=list)
    #: Drawings not started because the circuit breaker opened (#216).
    skipped: list[str] = field(default_factory=list)
    #: The circuit breaker opened: ``MAX_FINAL_FAILURES`` calls failed in this run of the command (technical only).
    tripped: bool = False
    #: The drawings to check, for the CLI and the app: id, scenes (1-based), reasons, measures (#275).
    flagged: list[dict[str, Any]] = field(default_factory=list)
    #: Scenes (index, 0-based) of each drawing of this command, to name the scenes to take up again.
    scenes_of: dict[str, list[int]] = field(default_factory=dict)

    def summary(self) -> dict[str, Any]:
        """What the app shows after the task (#216): counts and the scenes to take up again (numbers shown,
        1-based)."""

        def scenes(ids: Iterable[str]) -> list[int]:
            return sorted({i + 1 for each in ids for i in self.scenes_of.get(each, [])})

        return {
            "drawn": len(self.drawn),
            "reused": len(self.reused) + len(self.manual),
            "refused": sorted(self.refused),
            "refused_scenes": scenes(self.refused),
            "flagged": self.flagged,
            "failed": sorted(self.failed),
            "failed_scenes": scenes(self.failed),
            "skipped": len(self.skipped),
            "skipped_scenes": scenes(self.skipped),
            "tripped": self.tripped,
        }


def flagged_lines(flagged: list[dict[str, Any]]) -> list[str]:
    """The « Dessins à vérifier » of a command, in French, with what to type for each one (#275)."""
    if not flagged:
        return []
    lines = [f"Dessins à vérifier ({len(flagged)}) :"]
    for item in flagged:
        numbers = ", ".join(str(n) for n in item["scenes"]) or "?"
        plural = "scènes" if len(item["scenes"]) > 1 else "scène"
        lines.append(f"  {item['id']} ({plural} {numbers} : {' ; '.join(item['reasons'])})")
        lines.append(
            f"    gratuit : video-gen layers RUN --keep {item['id']}   |   payant : video-gen layers RUN --redraw "
            f"{item['id']}"
        )
    return lines
