"""Who may import whom, and how big a file or a function may be (#445).

Layers, top to bottom: ``app`` and ``cli`` → ``workflow`` → ``engines`` → ``connectors`` → ``core``. A module imports
its own layer or a lower one; a late import (inside a function) counts like any other. The modules not moved to their
folder yet are placed by ``PLACES``. What breaks a rule today is named one by one below: **these lists only shrink**.

Written with ``ast`` rather than import-linter: its engine is compiled code, and the standard library is enough here.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).parent.parent / "src"
PACKAGE = "video_pipeline"
LAYERS = ("core", "connectors", "engines", "workflow", "app")
MAX_FILE_LINES = 800
MAX_FUNCTION_LINES = 120


def _words(text: str) -> list[str]:
    return text.split()


#: Where each module outside the layer folders belongs. A folder name covers what it holds.
PLACES: dict[str, str] = {
    **dict.fromkeys(
        _words(
            "theme_suggester script_generator script_review script_rewrite script_style scene_structure plan_writer "
            "motion_writer proofreader silent_edits silent_voice fact_checker hook_engine title_engine voice_generator "
            "voices visuals layers archive image_texts image_rewriter shot_review motion2d scene2d_effects clips "
            "clip_motion music music_generator sfx_generator ambience loudness user_folders captions "
            "caption_widths camera effects transitions assembler scene_render preview_state publishing"
        ),
        "engines",
    ),
    **dict.fromkeys(_words("pipeline validation scene_validation planning quality review check"), "workflow"),
    **dict.fromkeys(_words("app cli main worker bug_report models_download"), "app"),
    **{layer: layer for layer in LAYERS},
}

#: Imports of a higher layer that exist today (``importer -> imported``).
UPWARD_TODAY: frozenset[str] = frozenset(
    {
        "pipeline -> app.hook_choice",
        "scene_render -> pipeline",
        "validation -> app.hook_choice",
    }
)

#: Files longer than MAX_FILE_LINES and functions longer than MAX_FUNCTION_LINES today.
LONG_TODAY: frozenset[str] = frozenset(
    {
        "app/engine2d_api.py",
        "app/engine2d_api.py::register",
        "app/run_detail.py",
        "app/run_detail.py::build_detail",
        "app/server.py",
        "app/server.py::create_app",
        "app/shots_api.py::register",
        "core/config.py",
        "hook_engine.py",
        "main.py::build_parser",
        "main.py::run_command",
        "pipeline.py",
        "planning.py::plan_run",
        "validation.py",
    }
)


#: The libraries that reach a service, and who besides ``connectors`` may import them: the app's update of itself.
NETWORK_LIBRARIES = ("requests", "httpx", "anthropic", "elevenlabs", "edge_tts", "urllib.request", "http.client")
NETWORK_ALLOWED = frozenset({"app.self_update", "app.updates"})
#: Who may start a process for ffmpeg: its connector, and the frame pipe of the 2D renderer.
FFMPEG_STARTERS = frozenset({"connectors.ffmpeg", "motion2d.writer"})


def _modules() -> dict[str, Path]:
    """Every module of the package, by its name without the package (``""`` for the root ``__init__``)."""
    found = {}
    for path in sorted((SRC / PACKAGE).rglob("*.py")):
        parts = list(path.relative_to(SRC / PACKAGE).with_suffix("").parts)
        if parts[-1] == "__init__":
            parts.pop()
        found[".".join(parts)] = path
    return found


def _place(module: str) -> str | None:
    """The layer of a module: its own entry, else the one of the closest folder holding it."""
    parts = module.split(".")
    while parts:
        layer = PLACES.get(".".join(parts))
        if layer:
            return layer
        parts.pop()
    return None


def _imports(module: str, path: Path, modules: dict[str, Path]) -> set[str]:
    """The modules of the package that ``module`` imports, wherever in the file the import is written."""
    is_package = path.name == "__init__.py"
    package = module.split(".") if module else []
    if not is_package:
        package = package[:-1]
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names if a.name.split(".")[0] == PACKAGE]
            found.update(name.removeprefix(PACKAGE).lstrip(".") for name in names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package[: len(package) - node.level + 1]
            elif (node.module or "").split(".")[0] == PACKAGE:
                base = []
            else:
                continue
            tail = (node.module or "").split(".") if node.module else []
            if not node.level:
                tail = tail[1:]
            source = ".".join([*base, *tail])
            for alias in node.names:
                child = f"{source}.{alias.name}".lstrip(".")
                found.add(child if child in modules else source)
    return {name for name in found if name in modules and name and name != module}


def upward_imports() -> set[str]:
    modules = _modules()
    found = set()
    for module, path in modules.items():
        if not module:
            continue
        mine = LAYERS.index(str(_place(module)))
        for imported in _imports(module, path, modules):
            if LAYERS.index(str(_place(imported))) > mine:
                found.add(f"{module} -> {imported}")
    return found


def long_things() -> set[str]:
    found = set()
    for path in _modules().values():
        name = path.relative_to(SRC / PACKAGE).as_posix()
        text = path.read_text(encoding="utf-8")
        if len(text.splitlines()) > MAX_FILE_LINES:
            found.add(name)

        def visit(node: ast.AST, prefix: str, name: str = name) -> None:
            for child in ast.iter_child_nodes(node):
                if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                    qualified = f"{prefix}{child.name}"
                    long = (child.end_lineno or child.lineno) - child.lineno + 1 > MAX_FUNCTION_LINES
                    if long and not isinstance(child, ast.ClassDef):
                        found.add(f"{name}::{qualified}")
                    visit(child, f"{qualified}.")
                else:
                    visit(child, prefix)

        visit(ast.parse(text), "")
    return found


def test_every_module_has_a_layer() -> None:
    assert [m for m in _modules() if m and _place(m) is None] == []


def test_no_import_goes_up_a_layer() -> None:
    found = upward_imports()
    assert sorted(found - UPWARD_TODAY) == [], "import d'une couche supérieure"
    assert sorted(UPWARD_TODAY - found) == [], "à retirer de UPWARD_TODAY : la liste ne fait que diminuer"


def test_no_new_long_file_or_function() -> None:
    found = long_things()
    assert sorted(found - LONG_TODAY) == [], f"fichier > {MAX_FILE_LINES} ou fonction > {MAX_FUNCTION_LINES} lignes"
    assert sorted(LONG_TODAY - found) == [], "à retirer de LONG_TODAY : la liste ne fait que diminuer"


def _external(path: Path) -> set[str]:
    """The absolute modules a file imports, wherever the import is written."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            found.update([node.module, *(f"{node.module}.{a.name}" for a in node.names)])
    return found


def test_only_the_connectors_reach_a_service() -> None:
    found = [
        f"{module} -> {name}"
        for module, path in _modules().items()
        if module.split(".")[0] != "connectors" and module not in NETWORK_ALLOWED
        for name in _external(path)
        if name in NETWORK_LIBRARIES or name.split(".")[0] in NETWORK_LIBRARIES
    ]
    assert sorted(found) == [], "un service s'appelle depuis connectors/"


def test_the_connectors_import_core_only() -> None:
    modules = _modules()
    found = [
        f"{module} -> {imported}"
        for module, path in modules.items()
        if module.split(".")[0] == "connectors"
        for imported in _imports(module, path, modules)
        if imported.split(".")[0] not in ("core", "connectors")
    ]
    assert sorted(found) == []


def test_elevenlabs_is_built_in_one_place() -> None:
    built = [m for m, p in _modules().items() for _ in range(p.read_text(encoding="utf-8").count("ElevenLabs("))]
    assert built == ["connectors.elevenlabs"]


def test_ffmpeg_is_started_in_one_place() -> None:
    """A module that looks ffmpeg up does not start processes itself."""
    found = []
    for module, path in _modules().items():
        if module in FFMPEG_STARTERS or module == "core.tools":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        calls = {ast.unparse(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}
        looks_up = calls & {"ffmpeg", "ffprobe", "tools.ffmpeg", "tools.ffprobe", "find_tool"}
        starts = {c for c in calls if c.startswith("subprocess.")}
        if looks_up and starts:
            found.append(f"{module} : {', '.join(sorted(starts))}")
    assert found == []
