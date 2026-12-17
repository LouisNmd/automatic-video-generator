"""The journal of the refusals of the layer drawings, and its report (#257).

Every check of a drawing that found something to say (hard or soft) adds one line to ``visuals/layers/refusals.jsonl``:
the drawing, its kind, the try, the codes and reasons, and what was measured (share of green border, contact with each
edge, share changed…). The proof of a refusal used to be thrown away; with it, a threshold can be calibrated on facts
and a drawing refused for nothing can be judged by eye. The journal is read tolerantly (a damaged line is skipped, a
run without one has an empty report) and **never sends anything over the network**.
"""

from __future__ import annotations

import json
import statistics
import threading
from pathlib import Path
from typing import Any

from loguru import logger
from pydantic import BaseModel, Field

REFUSALS = "refusals.jsonl"


class KeepResult(BaseModel):
    """What happened when a refused drawing was kept as it is (free)."""

    layer: str
    #: What to know before trusting it: marks not computed, legs not separable (French sentences).
    warnings: list[str] = Field(default_factory=list)


class RecheckResult(BaseModel):
    """What happened when the refused drawings were checked again with the current rules (free, no call)."""

    #: Drawings that pass now.
    accepted: list[str] = Field(default_factory=list)
    #: Drawings still refused, with their reasons now (id → French sentences).
    still_refused: dict[str, list[str]] = Field(default_factory=dict)
    #: Drawings whose file could not be read (id → why).
    unreadable: dict[str, str] = Field(default_factory=dict)


def write_journal(layers_dir: Path, line: dict[str, Any], lock: threading.Lock | None = None) -> None:
    """Add one line to the journal (append only; a failed write never stops a paid drawing)."""
    try:
        layers_dir.mkdir(parents=True, exist_ok=True)
        text = json.dumps(line, ensure_ascii=False) + "\n"
        with lock or threading.Lock(), (layers_dir / REFUSALS).open("a", encoding="utf-8") as handle:
            handle.write(text)
    except OSError as e:
        logger.warning(f"Journal des refus non écrit : {e}")


def latest_measures(layers_dir: Path, layer_id: str) -> dict[str, float]:
    """What the last check of a drawing measured (empty when the journal has nothing on it)."""
    found: dict[str, float] = {}
    for line in read_journal(layers_dir):
        if line.get("layer") == layer_id and isinstance(line.get("measures"), dict):
            found = {str(k): float(v) for k, v in line["measures"].items() if isinstance(v, (int, float))}
    return found


def read_journal(layers_dir: Path) -> list[dict[str, Any]]:
    """The lines of the journal that can be read (a run without one, or a damaged line, is never an error)."""
    path = layers_dir / REFUSALS
    if not path.is_file():
        return []
    lines: list[dict[str, Any]] = []
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            found = json.loads(raw)
        except ValueError:
            continue
        if isinstance(found, dict):
            lines.append(found)
    return lines


class Spread(BaseModel):
    """The values measured for one quantity over several refusals."""

    name: str
    count: int
    low: float
    median: float
    high: float


class CodeStats(BaseModel):
    code: str
    #: A French sentence of this refusal (the first one met).
    french: str
    count: int
    #: Drawings (ids) refused for this code.
    layers: list[str] = Field(default_factory=list)
    measures: list[Spread] = Field(default_factory=list)


class KindStats(BaseModel):
    kind: str
    #: Number of drawings of this kind that appear in the journal.
    drawings: int
    codes: list[CodeStats] = Field(default_factory=list)


class RefusalReport(BaseModel):
    """The refusals of a run by kind of drawing and by code, with the values measured (free: no network)."""

    #: Number of lines read.
    lines: int = 0
    kinds: list[KindStats] = Field(default_factory=list)


def report(layers_dir: Path) -> RefusalReport:
    """Group the journal by kind of drawing and by code."""
    lines = read_journal(layers_dir)
    by_kind: dict[str, dict[str, dict[str, Any]]] = {}
    drawings: dict[str, set[str]] = {}
    for line in lines:
        kind = str(line.get("kind", "?"))
        layer = str(line.get("layer", "?"))
        drawings.setdefault(kind, set()).add(layer)
        raw_measures = line.get("measures")
        measures: dict[str, Any] = raw_measures if isinstance(raw_measures, dict) else {}
        for refusal in line.get("refusals") or []:
            if not isinstance(refusal, dict):
                continue
            code = str(refusal.get("code", "?"))
            slot = by_kind.setdefault(kind, {}).setdefault(
                code, {"french": str(refusal.get("french", "")), "count": 0, "layers": [], "values": {}}
            )
            slot["count"] += 1
            if layer not in slot["layers"]:
                slot["layers"].append(layer)
            for name, value in measures.items():
                if isinstance(value, int | float):
                    slot["values"].setdefault(name, []).append(float(value))
    kinds: list[KindStats] = []
    for kind in sorted(by_kind):
        codes = [
            CodeStats(
                code=code,
                french=slot["french"],
                count=slot["count"],
                layers=sorted(slot["layers"]),
                measures=[
                    Spread(
                        name=name,
                        count=len(values),
                        low=min(values),
                        median=statistics.median(values),
                        high=max(values),
                    )
                    for name, values in sorted(slot["values"].items())
                ],
            )
            for code, slot in sorted(by_kind[kind].items(), key=lambda kv: -kv[1]["count"])
        ]
        kinds.append(KindStats(kind=kind, drawings=len(drawings.get(kind, ())), codes=codes))
    return RefusalReport(lines=len(lines), kinds=kinds)


def render(found: RefusalReport) -> str:
    """The report as text for ``video-gen layers RUN --report``."""
    if not found.lines:
        return "Aucun refus enregistré pour cette vidéo."
    out = [f"{found.lines} contrôles avec au moins un refus."]
    for kind in found.kinds:
        out.append(f"\n{kind.kind} ({kind.drawings} dessins)")
        for code in kind.codes:
            out.append(f"  {code.code} : {code.count} fois ({code.french}) ; dessins : {', '.join(code.layers)}")
            for m in code.measures:
                out.append(f"    {m.name} : de {m.low:g} à {m.high:g} (médiane {m.median:g}, {m.count} mesures)")
    return "\n".join(out)
