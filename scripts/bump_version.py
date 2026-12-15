"""Change la version de l'application aux cinq endroits où elle est écrite et date le CHANGELOG (#210).

Utilisé par ``.github/workflows/release.yml`` : l'action de release change elle-même la version, sans PR.

    python scripts/bump_version.py --bump patch|minor|major [--dry-run]
    python scripts/bump_version.py --version X.Y.Z [--dry-run]
    python scripts/bump_version.py --check
    python scripts/bump_version.py --bump patch --print-target   # seulement la version cible

Les cinq endroits : ``src/video_pipeline/__init__.py``, ``pyproject.toml``, ``frontend/package.json``,
``frontend/package-lock.json`` (racine et ``packages[""]``) et ``frontend/openapi.json`` (``info.version``). Le
``CHANGELOG.md`` voit sa section « Non publié » renommée « X.Y.Z — mois année » (mois en français, heure de Paris).

Bibliothèque standard seulement. Tout est calculé avant la première écriture : une erreur ne laisse rien à moitié fait.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

INIT = Path("src/video_pipeline/__init__.py")
PYPROJECT = Path("pyproject.toml")
PACKAGE = Path("frontend/package.json")
LOCK = Path("frontend/package-lock.json")
OPENAPI = Path("frontend/openapi.json")
CHANGELOG = Path("CHANGELOG.md")

VERSION_RE = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")
INIT_RE = re.compile(r'^__version__ = "(.*)"$', re.M)
PYPROJECT_RE = re.compile(r'^version = "(.*)"$', re.M)
UNRELEASED = "## Non publié"
MONTHS = [
    "janvier", "février", "mars", "avril", "mai", "juin",
    "juillet", "août", "septembre", "octobre", "novembre", "décembre",
]  # fmt: skip


class BumpError(Exception):
    """A refusal with a French message that says what to do."""


@dataclass(frozen=True)
class Change:
    """One file to write: its path (relative to the root) and its new text."""

    path: Path
    before: str
    after: str


def _read(root: Path, path: Path) -> str:
    try:
        return (root / path).read_text(encoding="utf-8")
    except OSError as error:
        raise BumpError(f"Fichier illisible : {path} ({error.strerror or error})") from error


def _json_text(data: Any) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _found(pattern: re.Pattern[str], text: str, path: Path) -> str:
    matches = pattern.findall(text)
    if len(matches) != 1:
        raise BumpError(f"Version introuvable (ou en double) dans {path}.")
    return str(matches[0])


def versions(root: Path) -> dict[str, str]:
    """The version written at each of the five places, by label."""
    lock = json.loads(_read(root, LOCK))
    return {
        str(INIT): _found(INIT_RE, _read(root, INIT), INIT),
        str(PYPROJECT): _found(PYPROJECT_RE, _read(root, PYPROJECT), PYPROJECT),
        str(PACKAGE): str(json.loads(_read(root, PACKAGE)).get("version")),
        f"{LOCK} (racine)": str(lock.get("version")),
        f'{LOCK} (packages[""])': str(lock.get("packages", {}).get("", {}).get("version")),
        f"{OPENAPI} (info.version)": str(json.loads(_read(root, OPENAPI)).get("info", {}).get("version")),
    }


def current_version(root: Path) -> str:
    """The version of the code (``__version__``)."""
    return _found(INIT_RE, _read(root, INIT), INIT)


def check(root: Path) -> list[str]:
    """Problems found (empty when every place has the same version)."""
    found = versions(root)
    if len(set(found.values())) <= 1:
        return []
    lines = "\n".join(f"  {place} : {value}" for place, value in found.items())
    return [f"Les versions ne concordent pas :\n{lines}"]


def _parse(version: str) -> tuple[int, int, int]:
    if not VERSION_RE.fullmatch(version):
        raise BumpError(f"Version mal formée : « {version} » (attendu : X.Y.Z, par exemple 0.9.0).")
    major, minor, patch = (int(part) for part in version.split("."))
    return major, minor, patch


def next_version(current: str, bump: str = "patch", exact: str | None = None) -> str:
    """The target version: ``exact`` wins, else ``current`` raised by ``bump`` (patch, minor or major)."""
    if exact:
        _parse(exact)
        return exact
    major, minor, patch = _parse(current)
    if bump == "patch":
        return f"{major}.{minor}.{patch + 1}"
    if bump == "minor":
        return f"{major}.{minor + 1}.0"
    if bump == "major":
        return f"{major + 1}.0.0"
    raise BumpError(f"Incrément inconnu : « {bump} » (patch, minor ou major).")


def _unreleased(changelog: str) -> tuple[int, int, str]:
    """Start, end and body of the « Non publié » section; refuses a missing or empty one."""
    start = changelog.find(UNRELEASED + "\n")
    if start == -1 or (start > 0 and changelog[start - 1] != "\n"):
        raise BumpError("Rien à publier : ajoutez les changements sous « Non publié » dans CHANGELOG.md.")
    body_start = start + len(UNRELEASED) + 1
    following = re.search(r"^## ", changelog[body_start:], re.M)
    end = body_start + following.start() if following else len(changelog)
    body = changelog[body_start:end]
    if not body.strip():
        raise BumpError("Rien à publier : ajoutez les changements sous « Non publié » dans CHANGELOG.md.")
    return start, body_start, body


def today_in_paris() -> date:
    return datetime.now(ZoneInfo("Europe/Paris")).date()


def plan(root: Path, version: str, today: date) -> list[Change]:
    """Every file change for ``version``, computed without writing anything. Raises ``BumpError`` to refuse."""
    _parse(version)
    current = current_version(root)
    if _parse(version) <= _parse(current):
        raise BumpError(f"La version {version} doit être supérieure à la version actuelle ({current}).")
    changes: list[Change] = []

    def add(path: Path, before: str, after: str) -> None:
        if after != before:
            changes.append(Change(path, before, after))

    init = _read(root, INIT)
    add(INIT, init, INIT_RE.sub(f'__version__ = "{version}"', init, count=1))
    pyproject = _read(root, PYPROJECT)
    _found(PYPROJECT_RE, pyproject, PYPROJECT)
    add(PYPROJECT, pyproject, PYPROJECT_RE.sub(f'version = "{version}"', pyproject, count=1))

    package_text = _read(root, PACKAGE)
    package = json.loads(package_text)
    package["version"] = version
    add(PACKAGE, package_text, _json_text(package))
    lock_text = _read(root, LOCK)
    lock = json.loads(lock_text)
    lock["version"] = version
    lock.setdefault("packages", {}).setdefault("", {})["version"] = version
    add(LOCK, lock_text, _json_text(lock))
    openapi_text = _read(root, OPENAPI)
    openapi = json.loads(openapi_text)
    openapi.setdefault("info", {})["version"] = version
    add(OPENAPI, openapi_text, _json_text(openapi))

    changelog = _read(root, CHANGELOG)
    start, body_start, _ = _unreleased(changelog)
    title = f"## {version} — {MONTHS[today.month - 1]} {today.year}\n"
    add(CHANGELOG, changelog, changelog[:start] + title + changelog[body_start:])
    return changes


def _write_atomic(path: Path, text: str) -> None:
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def apply(root: Path, version: str, today: date | None = None) -> list[Change]:
    """Write ``version`` at the five places and date the CHANGELOG. Nothing is written when a step is refused."""
    changes = plan(root, version, today or today_in_paris())
    for change in changes:
        _write_atomic(root / change.path, change.after)
    return changes


def describe(changes: list[Change]) -> str:
    """The lines that change, for ``--dry-run`` and the rehearsal log."""
    out: list[str] = []
    for change in changes:
        old, new = change.before.splitlines(), change.after.splitlines()
        out.append(f"{change.path}")
        out.extend(f"  - {a}\n  + {b}" for a, b in zip(old, new, strict=False) if a != b)
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0] if __doc__ else None)
    parser.add_argument("--bump", choices=["patch", "minor", "major"], default="patch")
    parser.add_argument("--version", help="version exacte X.Y.Z (l'emporte sur --bump)")
    parser.add_argument("--dry-run", action="store_true", help="affiche ce qui changerait, n'écrit rien")
    parser.add_argument("--check", action="store_true", help="vérifie que les cinq versions concordent")
    parser.add_argument("--print-target", action="store_true", help="affiche la version cible et s'arrête")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    args = parser.parse_args(argv)
    try:
        if args.check:
            problems = check(args.root)
            print("\n".join(problems) if problems else f"Versions concordantes : {current_version(args.root)}")
            return 1 if problems else 0
        target = next_version(current_version(args.root), args.bump, args.version)
        if args.print_target:
            print(target)
            return 0
        if args.dry_run:
            print(f"Version {current_version(args.root)} -> {target} (simulation, rien n'est écrit)")
            print(describe(plan(args.root, target, today_in_paris())))
            return 0
        changes = apply(args.root, target)
        print(f"Version {target} écrite dans {len(changes)} fichiers.")
        return 0
    except BumpError as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
