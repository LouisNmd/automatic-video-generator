"""Décide si la release doit tester la mise à jour de l'app : seulement quand elle a pu changer (#386).

    python scripts/needs_update_test.py [--exclude vX.Y.Z]

Écrit deux lignes : ``true`` ou ``false``, puis la raison. Compare le commit courant à la dernière version (tag
``v*``) ; sans tag, le test est lancé. Bibliothèque standard seulement.
"""

from __future__ import annotations

import argparse
import subprocess
from fnmatch import fnmatch

import tomllib

#: La seule liste : le code de la mise à jour, du démarrage et de la fabrication de l'app. De ``pyproject.toml``,
#: seules les dépendances comptent (sa version change à chaque release).
WATCHED = (
    "src/video_pipeline/app/self_update.py",
    "src/video_pipeline/app/swap.sh",
    "src/video_pipeline/app/updates.py",
    "src/video_pipeline/app/routes/update.py",
    "src/video_pipeline/app/launcher.py",
    "src/video_pipeline/app/store.py",
    "src/video_pipeline/main.py",
    "src/video_pipeline/app/cli/__init__.py",
    "packaging/*",
    ".github/workflows/release.yml",
)


def dependencies(pyproject: str) -> tuple[object, ...]:
    data = tomllib.loads(pyproject)
    project = data.get("project", {})
    return (
        data.get("build-system", {}).get("requires"),
        project.get("requires-python"),
        project.get("dependencies"),
        project.get("optional-dependencies", {}).get("app"),
    )


def decide(changed: list[str], old_pyproject: str, new_pyproject: str) -> tuple[bool, str]:
    """``changed``: les fichiers modifiés depuis la dernière version."""
    watched = [path for path in changed if any(fnmatch(path, pattern) for pattern in WATCHED)]
    if "pyproject.toml" in changed and dependencies(old_pyproject) != dependencies(new_pyproject):
        watched.append("pyproject.toml (dépendances)")
    if watched:
        return True, "fichiers modifiés : " + ", ".join(watched)
    return False, "ni la mise à jour ni la fabrication de l'app n'ont changé"


def git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--exclude", default="", help="tag de la version en cours de publication")
    exclude = parser.parse_args().exclude
    tags = git("tag", "--list", "v*", "--merged", "HEAD", "--sort=-v:refname").split()
    last = next((tag for tag in tags if tag != exclude), None)
    if last is None:
        print("true\naucune version précédente trouvée")
        return
    changed = git("diff", "--name-only", "--no-renames", last, "HEAD").splitlines()
    wanted, reason = decide(changed, git("show", f"{last}:pyproject.toml"), git("show", "HEAD:pyproject.toml"))
    print(f"{str(wanted).lower()}\n{reason} (depuis {last})")


if __name__ == "__main__":
    main()
