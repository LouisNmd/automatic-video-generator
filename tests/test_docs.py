"""The guides cite files that exist, and the root guide stays short (#451).

A guide that names a moved or removed file sends its reader, person or agent, to the wrong place. Only what is written
between backticks is checked: that is how every file is cited.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src" / "video_pipeline"
MAX_ROOT_GUIDE_BYTES = 20_000
#: A file of the repository named with its folder, also inside a command or a code block.
IN_COMMAND = re.compile(
    r"(?<![\w./-])(?:scripts|tests|src|docs|prompts|packaging|config|frontend|\.github)/[\w./-]*\.(?:py|md|txt|json|yaml|yml|spec|ts|tsx|css)\b"
)

GUIDES = sorted(
    [
        ROOT / "CLAUDE.md",
        ROOT / "agent.md",
        ROOT / "README.md",
        ROOT / "frontend" / "CLAUDE.md",
        *(ROOT / "docs").glob("*.md"),
        *PACKAGE.rglob("CLAUDE.md"),
    ]
)

#: Names of files written in a run or in the data folder, or kept by the person: cited, never part of the repository.
NOT_IN_REPOSITORY = re.compile(
    r"^(\.env|settings\.json|app\.json|manifest\.json|.*<.*|.*NN.*|.*\*.*|.*….*|~.*|/.*|output/.*|visuals/.*|voice/.*|"
    r"segments/.*|clips/.*|ambiance/.*|cover/.*|cache/.*|update/.*|assets/musiques.*|cast/|secrets/|bin/|\.venv/bin/|_retirées/|_remplacées/|logs/)$"
)
CITED = re.compile(r"`([A-Za-z0-9_./~<>*…-]+\.(?:py|md|txt|json|jsonl|yaml|yml|toml|spec|sh|ts|tsx|css)|[\w./-]+/)`")


def _source_names() -> set[str]:
    """Every file name of the repository that a guide may cite without its folder, and the files a run writes."""
    folders = ("src", "tests", "scripts", "prompts", "config", "packaging", "frontend/src", "docs", "assets", ".github")
    names = {path.name for folder in folders for path in (ROOT / folder).rglob("*") if path.is_file()}
    code = "".join(path.read_text(encoding="utf-8") for path in PACKAGE.rglob("*.py"))
    return names | set(re.findall(r"""["']([\w.-]+\.(?:json|jsonl|md|txt|sh|yaml))["']""", code))


def _exists(cited: str, guide: Path, names: set[str]) -> bool:
    bases = (ROOT, guide.parent, PACKAGE, ROOT / "src", ROOT / "frontend", ROOT / "frontend" / "src")
    if any((base / cited).exists() for base in bases):
        return True
    if "/" not in cited.rstrip("/"):
        name = cited.rstrip("/")
        return name in names or any(path.is_dir() for path in PACKAGE.rglob(name))
    # A path shortened from the middle of the tree, e.g. ``visuals/history.py``.
    return any(path.as_posix().endswith(f"/{cited.rstrip('/')}") for path in ROOT.glob("src/**/*"))


def test_every_cited_path_exists() -> None:
    names = _source_names()
    missing = []
    for guide in GUIDES:
        for cited in CITED.findall(guide.read_text(encoding="utf-8")):
            if _exists(cited, guide, names) or NOT_IN_REPOSITORY.match(cited):
                continue
            missing.append(f"{guide.relative_to(ROOT)}: {cited}")
    assert missing == []


def test_every_file_of_a_command_exists() -> None:
    missing = [
        f"{guide.relative_to(ROOT)}: {cited}"
        for guide in GUIDES
        for cited in IN_COMMAND.findall(guide.read_text(encoding="utf-8"))
        if not any((base / cited).exists() for base in (ROOT, guide.parent, ROOT / "frontend"))
    ]
    assert missing == []


def test_the_root_guide_stays_short() -> None:
    assert (ROOT / "CLAUDE.md").stat().st_size <= MAX_ROOT_GUIDE_BYTES


def test_every_engine_has_its_guide() -> None:
    engines = [path for path in (PACKAGE / "engines").iterdir() if (path / "__init__.py").is_file()]
    assert sorted(path.name for path in engines if not (path / "CLAUDE.md").is_file()) == []
