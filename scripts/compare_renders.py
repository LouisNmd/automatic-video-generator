"""Are the rendered pictures and sound the same as on another commit? (#445)

Usage::

    python scripts/compare_renders.py origin/main

Both trees render the same demos without any API (``demo_edit.py``, ``demo_motion2d.py``), each with its own code, in
a temporary git worktree for the base; then every frame and every audio packet are compared by their checksum
(``ffmpeg -f framemd5``). Exit code 0 when all are identical, 1 otherwise. Renders are only byte-identical on one
machine: both sides are always drawn here.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _render(tree: Path, out: Path) -> None:
    """The two demos, with the code of ``tree`` only."""
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(tree / "src"), str(tree)])}
    out.mkdir(parents=True)
    for script, target in (("demo_edit.py", out / "montage.mp4"), ("demo_motion2d.py", out / "motion2d")):
        print(f"  {script}…", flush=True)
        subprocess.run(
            [sys.executable, str(tree / "scripts" / script), str(target)],
            cwd=tree,
            env=env,
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


def _checksums(video: Path) -> list[str]:
    """One line per decoded frame and audio packet; the header names the FFmpeg version, not the pictures."""
    sys.path.insert(0, str(ROOT / "src"))
    from video_pipeline.core.tools import ffmpeg

    found = subprocess.run(
        [ffmpeg(), "-v", "error", "-i", str(video), "-f", "framemd5", "-"], check=True, capture_output=True, text=True
    )
    return [line for line in found.stdout.splitlines() if not line.startswith("#")]


def compare(before: Path, after: Path) -> list[str]:
    """What differs between two folders of rendered videos, in French (empty when nothing does)."""
    names = {p.relative_to(before).as_posix() for p in before.rglob("*.mp4")}
    others = {p.relative_to(after).as_posix() for p in after.rglob("*.mp4")}
    found = [f"{name} : présent d'un seul côté" for name in sorted(names ^ others)]
    for name in sorted(names & others):
        a, b = _checksums(before / name), _checksums(after / name)
        different = sum(x != y for x, y in zip(a, b, strict=False)) + abs(len(a) - len(b))
        if different:
            found.append(f"{name} : {different} images ou paquets différents sur {max(len(a), len(b))}")
    return found


def main(base: str) -> int:
    with tempfile.TemporaryDirectory(prefix="compare_renders_") as folder:
        work = Path(folder)
        tree = work / "base"
        subprocess.run(["git", "worktree", "add", "--quiet", "--detach", str(tree), base], cwd=ROOT, check=True)
        try:
            print(f"Rendu de {base}…", flush=True)
            _render(tree, work / "before")
            print("Rendu du code actuel…", flush=True)
            _render(ROOT, work / "after")
            found = compare(work / "before", work / "after")
        finally:
            subprocess.run(["git", "worktree", "remove", "--force", str(tree)], cwd=ROOT, check=False)
    for line in found:
        print(line)
    print("Rendus différents." if found else "Rendus identiques.")
    return 1 if found else 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage : python scripts/compare_renders.py BASE (par exemple origin/main)", file=sys.stderr)
        sys.exit(2)
    sys.exit(main(sys.argv[1]))
