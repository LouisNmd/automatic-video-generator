"""The thumbnail of the publication (#118, #424): which scene, its settings, and the title burnt on its background.

Two stages, so that the server never loads OpenCV: the background (decor and outlined character, no title) is made by
``motion2d/thumbnail.py`` in the worker and cached in ``<run>/cover/``; the title is laid on it here with FFmpeg and
libass. ``cover.json`` keeps the choices, ``cover.png`` is the result. The thumbnail is in no stage fingerprint.

On Instagram photos with a face get more likes and comments (Bakhshi et al. 2014, real photos: the transfer to a
cartoon is to be checked by hand in YouTube Studio). The default cover is the first key frame whose shot is a close-up
with at least one character of the cast; without such a frame, the hook (scene 0). Louis can pick another key frame
in a short list. No absolute path is stored.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import tempfile
import unicodedata
from itertools import combinations, pairwise
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from .. import caption_widths
from ..core.config import resource_path
from ..core.tools import ffmpeg
from ..motion2d.model import METHOD_VERSION, models_available
from ..motion_writer import write_json_atomic
from ..title_engine import read_titles
from ..utils import escape_filter_path
from ..visuals import scene_image

COVER = "cover.png"
COVER_CHOICE = "cover.json"
BASE_DIR = "cover"
WIDTH, HEIGHT = 1080, 1920
#: Bumped when the look changes: the thumbnails made before are then said to be out of date.
VERSION = "2"
#: The title: each line fills this width, up to this ASS size; a block never taller than ``BLOCK``.
FILL, MAX_SIZE, BLOCK, SPACING = 880, 250, 395, 0.86
#: Where the title block starts (at the top) or ends (at the bottom): inside the central 3:4 (240 to 1680).
TOP_Y, BOTTOM_Y = 265, 1570
#: More words than this get a warning, never a block.
ADVISED_WORDS = 5
_FONT = "Titan One"
_FONTS = "assets/fonts"
_WEAK_ENDS = frozenset(
    re.findall(
        r"\w+",
        "LE LA LES L UN UNE DES DE DU D À AU AUX EN ET OU POUR SUR SOUS DANS AVEC SANS PAR CE CET CETTE CES SON SA "
        "SES LEUR LEURS QUI QUE QU NE SE",
    )
)

Style = Literal["A", "B", "C"]


class Choices(BaseModel):
    """``cover.json``. ``None`` means automatic (``style``, ``scene``) or the text of the titles (``text``)."""

    scene: int | None = None
    style: Style | None = None
    text: str | None = None
    #: Index of the yellow line; None = the last one, -1 = none.
    strong_line: int | None = None
    outline: bool = True
    #: Fingerprint of what ``cover.png`` was made from.
    made: str | None = None


class Background(BaseModel):
    """What the worker says about a background, beside it."""

    style: Style = "A"
    zone: Literal["top", "bottom"] = "top"
    figure: bool = False
    note: str = ""


def _scenes(script: dict[str, Any]) -> list[dict[str, Any]]:
    scenes = script.get("scenes")
    return [s for s in scenes if isinstance(s, dict)] if isinstance(scenes, list) else []


def candidates(run_dir: Path, script: dict[str, Any]) -> list[int]:
    """The scenes (0-based) that have a key frame, in order."""
    return [i for i in range(len(_scenes(script))) if scene_image(run_dir / "visuals", i) is not None]


def _is_character_closeup(scene: dict[str, Any]) -> bool:
    raw = scene.get("shot")
    shot: dict[str, Any] = raw if isinstance(raw, dict) else {}
    frame = str(shot.get("frame") or shot.get("action") or "").lower()
    characters = shot.get("characters")
    return "close-up" in frame.replace("close up", "close-up") and bool(characters)


def default_cover(run_dir: Path, script: dict[str, Any]) -> int | None:
    """The scene proposed as cover: the first character close-up with a key frame, else the hook, else None."""
    available = candidates(run_dir, script)
    scenes = _scenes(script)
    for index in available:
        if _is_character_closeup(scenes[index]):
            return index
    return available[0] if available else None  # the first key frame is the hook


def chosen_cover(run_dir: Path, script: dict[str, Any]) -> int | None:
    """The scene Louis picked (still valid), else the default one."""
    available = candidates(run_dir, script)
    try:
        picked = json.loads((run_dir / COVER_CHOICE).read_text(encoding="utf-8")).get("scene")
    except (OSError, ValueError, AttributeError):
        picked = None
    if isinstance(picked, int) and picked in available:
        return picked
    return default_cover(run_dir, script)


def read_choices(run_dir: Path) -> Choices:
    """Tolerant: an old ``{"scene": 3}`` is read, an unreadable file is all automatic."""
    try:
        return Choices.model_validate_json((run_dir / COVER_CHOICE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return Choices()


def save_choices(run_dir: Path, choices: Choices) -> None:
    write_json_atomic(run_dir / COVER_CHOICE, choices.model_dump(mode="json"))


def scene_of(run_dir: Path, script: dict[str, Any], choices: Choices) -> int:
    """The scene of the thumbnail.

    Raises:
        ValueError: (French) when the run has no key frame, or not for the chosen scene.
    """
    index = choices.scene if choices.scene is not None else default_cover(run_dir, script)
    if index is None or scene_image(run_dir / "visuals", index) is None:
        shown = "" if index is None else f" {index + 1}"
        raise ValueError(f"La scène{shown} n'a pas d'image clé : choisissez une autre scène pour la miniature.")
    return index


def characters_in(script: dict[str, Any], scene: int) -> int:
    scenes = _scenes(script)
    shot = scenes[scene].get("shot") if scene < len(scenes) else None
    return len(shot.get("characters") or []) if isinstance(shot, dict) else 0


def text_of(run_dir: Path, choices: Choices) -> str:
    """The typed text wins; else the one chosen with the titles (#425); else nothing (never the YouTube title)."""
    if choices.text is not None:
        return choices.text
    return read_titles(run_dir).chosen.thumbnail or ""


def background_key(run_dir: Path, script: dict[str, Any], choices: Choices) -> str:
    """Of everything the background depends on, but not the title."""
    scene = scene_of(run_dir, script, choices)
    image = scene_image(run_dir / "visuals", scene)
    assert image is not None  # checked by scene_of
    parts = [
        hashlib.sha256(image.read_bytes()).hexdigest(),
        choices.style,
        choices.outline,
        characters_in(script, scene),
        models_available(),
        VERSION,
        METHOD_VERSION,
    ]
    return hashlib.sha256(json.dumps(parts).encode("utf-8")).hexdigest()[:16]


def background_files(run_dir: Path, key: str) -> tuple[Path, Path]:
    folder = run_dir / BASE_DIR
    return folder / f"base-{key}.png", folder / f"base-{key}.json"


def read_background(run_dir: Path, key: str) -> Background | None:
    picture, info = background_files(run_dir, key)
    if not picture.is_file():
        return None
    try:
        return Background.model_validate_json(info.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def fingerprint(run_dir: Path, script: dict[str, Any], choices: Choices) -> str:
    parts = [background_key(run_dir, script, choices), title_lines(text_of(run_dir, choices)), choices.strong_line]
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def up_to_date(run_dir: Path, script: dict[str, Any], choices: Choices) -> bool:
    try:
        return (run_dir / COVER).is_file() and choices.made == fingerprint(run_dir, script, choices)
    except ValueError:
        return False


# ------------------------------------------------------------------ the title


def clean_title(text: str) -> str:
    """Capitals with their accents; no emoji, final period, ASS tag or control character (line breaks kept)."""
    text = text.replace("\\", "").replace("{", "").replace("}", "")
    kept = "".join(
        c
        for c in text
        if c == "\n" or not (unicodedata.category(c) in ("So", "Cc", "Cf", "Mn", "Sk") or ord(c) >= 0x1F000)
    )
    lines = [" ".join(line.split()) for line in unicodedata.normalize("NFC", kept).split("\n")]
    joined = "\n".join(line for line in lines if line)
    if joined.endswith(".") and not joined.endswith(".."):
        joined = joined[:-1].rstrip()
    return joined.upper()


def _size(line: str) -> float:
    """The ASS size at which ``line`` is ``FILL`` wide, capped."""
    width = caption_widths.text_width(line, 1562 / 1145, _FONT)  # width per unit of ASS size
    return min(MAX_SIZE, FILL / width) if width else MAX_SIZE


def _weak_end(line: str) -> bool:
    words = line.split()
    return bool(words) and (words[-1].strip("'’") in _WEAK_ENDS or words[-1].endswith(("'", "’")))


def _score(lines: list[str]) -> float:
    sizes = [_size(line) for line in lines]
    shrink = min(1.0, BLOCK / (sum(sizes) * SPACING))
    return min(sizes) * shrink * (0.7 if any(_weak_end(line) for line in lines[:-1]) else 1.0)


def title_lines(text: str) -> list[str]:
    """1 to 3 balanced lines; line breaks typed by the person are kept."""
    cleaned = clean_title(text)
    if "\n" in cleaned:
        lines = cleaned.split("\n")
        return [*lines[:2], " ".join(lines[2:])] if len(lines) > 2 else lines
    # A thousands group (« 2 000 ») is never cut.
    words = re.sub(r"(?<=\d) (?=\d{3}(?!\d))", "\u00a0", cleaned).split(" ")
    if words == [""]:
        return []
    options: list[list[str]] = []
    for count in range(1, min(3, len(words)) + 1):
        for cuts in combinations(range(1, len(words)), count - 1):
            edges = (0, *cuts, len(words))
            options.append([" ".join(words[a:b]).replace("\u00a0", " ") for a, b in pairwise(edges)])
    return max(options, key=lambda lines: (_score(lines), -len(lines)))


def _ass(lines: list[str], zone: str, strong_line: int | None) -> str:
    sizes = [_size(line) for line in lines]
    shrink = min(1.0, BLOCK / (sum(sizes) * SPACING))
    sizes = [size * shrink for size in sizes]
    strong = len(lines) - 1 if strong_line is None else strong_line
    y = TOP_Y if zone == "top" else BOTTOM_Y - sum(sizes) * SPACING
    events = []
    for number, (line, size) in enumerate(zip(lines, sizes, strict=True)):
        colour = "{\\c&H00D7FF&}" if number == strong else ""
        events.append(
            f"Dialogue: 0,0:00:00.00,0:00:09.00,T,,0,0,0,,{{\\an8\\pos(540,{int(y)})\\fs{int(size)}}}{colour}{line}"
        )
        y += size * SPACING
    header = (
        f"[Script Info]\nScriptType: v4.00+\nPlayResX: {WIDTH}\nPlayResY: {HEIGHT}\nWrapStyle: 2\n"
        "ScaledBorderAndShadow: yes\n[V4+ Styles]\nFormat: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,"
        "OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,"
        f"Shadow,Alignment,MarginL,MarginR,MarginV,Encoding\nStyle: T,{_FONT},100,&H00FFFFFF,&H00FFFFFF,&H00101010,"
        "&H90000000,0,0,0,0,100,100,0,0,1,11,7,8,0,0,0,1\n[Events]\n"
        "Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n"
    )
    return header + "\n".join(events) + "\n"


def compose(run_dir: Path, script: dict[str, Any], choices: Choices) -> Path:
    """Lay the title on the background (already made) into ``cover.png`` and record it. The caller holds the lock.

    Raises:
        ValueError: (French) when the background is not made or FFmpeg fails.
    """
    key = background_key(run_dir, script, choices)
    background = read_background(run_dir, key)
    if background is None:
        raise ValueError("Le fond de la miniature n'est pas encore préparé : relancez « Créer la miniature ».")
    lines = title_lines(text_of(run_dir, choices))
    with tempfile.TemporaryDirectory() as folder:
        partial = Path(folder) / COVER
        command = [ffmpeg(), "-v", "error", "-y", "-i", str(background_files(run_dir, key)[0])]
        if lines:
            ass = Path(folder) / "title.ass"
            ass.write_text(_ass(lines, background.zone, choices.strong_line), encoding="utf-8")
            fonts = escape_filter_path(resource_path(_FONTS))
            command += ["-vf", f"ass={escape_filter_path(ass)}:fontsdir={fonts}"]
        command += ["-frames:v", "1", "-update", "1", str(partial)]
        try:
            subprocess.run(command, check=True, capture_output=True, text=True)
        except subprocess.CalledProcessError as e:
            raise ValueError(f"FFmpeg n'a pas pu écrire la miniature : {(e.stderr or '')[-300:]}") from e
        (run_dir / COVER).write_bytes(partial.read_bytes())
    save_choices(run_dir, choices.model_copy(update={"made": fingerprint(run_dir, script, choices)}))
    return run_dir / COVER
