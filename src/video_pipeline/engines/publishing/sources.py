"""« Sources » of the publication texts (#503): the pages the fact-check opened for what it confirmed. No call.

Nothing is named that ``factcheck.json`` does not hold. A source cited for a claim that is false, doubtful or
unverified (a sentence of the person's own included, #465) is never shown, nor is one of a scene changed since it
was checked.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from ...core import run_state as rs
from ...core.files import read_json, write_json_atomic
from ...core.run_lock import run_lock
from ..factcheck.fact_checker import FactCheckReport, changed_scenes

MAX_SOURCES = 3
MAX_TITLE = 100
#: The choice of the box « Ajouter les sources », per video. Absent = checked.
CHOICE = "publication.json"


@dataclass(frozen=True)
class Source:
    title: str
    url: str

    @property
    def site(self) -> str:
        return (urlparse(self.url).hostname or "").lower().removeprefix("www.")


def find(run_dir: Path) -> tuple[list[Source], str]:
    """At most ``MAX_SOURCES``, one per site, the most used first; else none and why, in French."""
    script: dict[str, Any] | None = read_json(run_dir / rs.SCRIPT)
    try:
        report = FactCheckReport.load(run_dir / rs.FACTCHECK)
    except (OSError, ValueError):
        script = None
    if not script:
        return [], "Pas de sources : cette vidéo n'a pas de vérification des faits lisible."
    if not report.scene_hashes:
        return [], "Pas de sources : la vérification des faits est trop ancienne. Relancez-la pour en avoir."
    scenes = script.get("scenes") or []
    stale = set(changed_scenes(script, report))
    uses: dict[int, int] = {}
    refused: set[int] = set()
    for check in report.checks:
        if not 0 <= check.scene < len(scenes) or check.claim not in (scenes[check.scene].get("claims") or []):
            continue
        for number in set(check.source_numbers):
            if check.verdict != "confirmed":
                refused.add(number)
            elif check.scene not in stale:
                uses[number] = uses.get(number, 0) + 1
    found: dict[str, Source] = {}
    refused_urls = {report.sources[n - 1].get("url") for n in refused if 1 <= n <= len(report.sources)}
    for number in sorted(uses, key=lambda n: (-uses[n], n)):
        if not 1 <= number <= len(report.sources) or len(found) == MAX_SOURCES:
            continue
        source = _source(report.sources[number - 1])
        if source and source.url not in refused_urls:
            found.setdefault(source.site, source)
    if not found:
        return [], "Pas de sources : aucune affirmation confirmée du script n'a de source utilisable."
    return list(found.values()), ""


def _source(raw: dict[str, str]) -> Source | None:
    url = str(raw.get("url") or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or any(c.isspace() or c in "<>" for c in url):
        return None
    # A page title is web text: one line, without the characters YouTube refuses in a description.
    title = " ".join(str(raw.get("title") or "").replace("<", " ").replace(">", " ").split())
    if len(title) > MAX_TITLE:
        title = title[: MAX_TITLE - 1].rstrip() + "…"
    return Source(title or parsed.hostname, url)


def wanted(run_dir: Path) -> bool:
    choice = read_json(run_dir / CHOICE)
    return bool(choice.get("sources", True)) if isinstance(choice, dict) else True


def set_wanted(run_dir: Path, value: bool) -> None:
    with run_lock(run_dir, "published"):
        write_json_atomic(run_dir / CHOICE, {"sources": value})
