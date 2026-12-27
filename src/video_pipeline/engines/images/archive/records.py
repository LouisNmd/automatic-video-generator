"""What a run remembers of its archive pictures (``visuals/archive.json``).

A record is tied to the content of the file, not to a flag: a scene shows an archive when its image is one
of the recorded files. A picture dropped or drawn over it is no longer one, and restoring it from the history
makes it one again, with its credit. Records are never removed.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

from ....connectors.wikimedia import ArchivePicture
from ....core import run_state as rs
from ....core.files import write_json_atomic
from ....core.hashing import sha256_file
from ....core.run_files import CREDITS, scene_image

RECORDS = "archive.json"
CREDIT_PREFIX = "Image d'archive : "


class Record(BaseModel):
    scene: int
    sha256: str
    title: str
    author: str
    license: str
    source_url: str
    credit_text: str
    date: str
    #: The scene's animation mode before the archive, given back when it is removed.
    previous_mode: str | None = None


class Records(BaseModel):
    images: list[Record] = Field(default_factory=list)


def load(run_dir: Path) -> Records:
    try:
        data = json.loads((run_dir / rs.VISUALS_DIR / RECORDS).read_text(encoding="utf-8"))
        return Records.model_validate(data)
    except (OSError, ValueError, ValidationError):
        return Records()


def credit_text(found: ArchivePicture) -> str:
    """Title, author, licence and page: what CC BY and CC BY-SA ask for."""
    if not (found.title and found.author and found.license and found.page_url):
        raise ValueError("Crédit incomplet : l'image n'est pas utilisable.")
    return f"{CREDIT_PREFIX}« {found.title} », {found.author}, {found.license}, Wikimedia Commons ({found.page_url})"


def shown_at(timing: dict[str, object] | None) -> str:
    """« 0:18 à 0:23 » from the scene of ``timeline.json``; empty without a voice."""
    try:
        start = float(str((timing or {})["start"]))
        end = start + float(str((timing or {})["duration"]))
    except (KeyError, ValueError):
        return ""
    return " à ".join(f"{int(t) // 60}:{int(t) % 60:02d}" for t in (start, end))


def active(run_dir: Path) -> dict[int, Record]:
    """Scene → record, for the scenes that show an archive picture now."""
    records = {record.sha256: record for record in load(run_dir).images}
    if not records:
        return {}
    shown = {}
    visuals = run_dir / rs.VISUALS_DIR
    for index in range(_scene_count(run_dir)):
        image = scene_image(visuals, index)
        if image is not None and (record := records.get(sha256_file(image))) is not None:
            shown[index] = record
    return shown


def _scene_count(run_dir: Path) -> int:
    try:
        return len(json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))["scenes"])
    except (OSError, ValueError, KeyError, TypeError):
        return 0


def add(run_dir: Path, scene: int, image: Path, found: ArchivePicture, previous_mode: str | None) -> Record:
    record = Record(
        scene=scene,
        sha256=sha256_file(image),
        title=found.title,
        author=found.author,
        license=found.license,
        source_url=found.page_url,
        credit_text=credit_text(found),
        date=datetime.now().isoformat(timespec="seconds"),
        previous_mode=previous_mode,
    )
    records = load(run_dir)
    records.images = [r for r in records.images if r.sha256 != record.sha256] + [record]
    write_json_atomic(run_dir / rs.VISUALS_DIR / RECORDS, records.model_dump())
    return record


def credits(run_dir: Path) -> list[str]:
    return [record.credit_text for _, record in sorted(active(run_dir).items())]


def sync_credits(run_dir: Path) -> None:
    """The archive lines of ``credits.txt`` follow the pictures the video shows."""
    path = run_dir / CREDITS
    old = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    lines = [line for line in old if not line.startswith(CREDIT_PREFIX)] + credits(run_dir)
    if lines != old:
        path.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
