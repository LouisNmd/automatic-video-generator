"""Kinetic "meme" captions (ASS) built from the voice-over word timings.

Words are shown in small groups (2-3 words). The word being spoken is
highlighted and slightly enlarged, the others stay white. Timings come from
the TTS engine, so no transcription (Whisper) is needed.

The first scene is different (#191): its whole sentence is on screen from the very first frame to the end of the
scene, in place of the groups of words, so that whoever watches without sound reads what the voice says.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import Any

from loguru import logger

from ...core.config import CaptionsConfig, Settings
from ...core.numbers_fr import merge_numbers
from ...core.timeline import Timeline, WordTiming
from .caption_widths import ass_bold, ass_size, descent, key_size, key_width, text_width
from .key_words import key_words

# Punctuation that ends a caption group (the next word starts a new group).
_GROUP_BREAKERS = (".", "!", "?", "…")
# Punctuation that ends a line: with a single line it therefore ends the group.
_LINE_BREAKERS = (",", ";", ":")
# Punctuation removed from the displayed words (meme style keeps ! and ?).
_STRIPPED = ",;:."


class CaptionsGenerator:
    """Write kinetic ASS subtitles from a :class:`Timeline`."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def generate(
        self,
        timeline: Timeline,
        output_path: Path,
        scenes: list[dict[str, Any]] | None = None,
    ) -> Path:
        """``scenes``: the scenes of ``script.json`` (raw), whose ``emphasis`` word is shown apart."""
        emphasized, _warnings = key_words(scenes or [], timeline)
        shown, sources = displayed(timeline, self.settings.captions)
        key = {n for group in emphasized.values() for n in group}
        content = build_ass(
            shown.words,
            self.settings.captions,
            self.settings.assembler.size,
            {n for n, replaced in enumerate(sources) if key.intersection(replaced)},
            opening_of(shown),
            scene_starts(shown),
        )
        output_path.write_text(content, encoding="utf-8")
        logger.info(f"Captions saved to {output_path}")
        for issue in reading_speed(timeline, self.settings.captions):
            logger.warning(f"Sous-titres : {issue.message}")
        for problem in opening_problems(timeline, self.settings.captions, self.settings.assembler.size):
            logger.warning(f"Sous-titres : {problem}")
        high = height_problem(self.settings.captions, self.settings.assembler.size)
        if high:
            logger.warning(high)
        return output_path


def displayed(timeline: Timeline, config: CaptionsConfig) -> tuple[Timeline, list[tuple[int, ...]]]:
    """The timeline as the captions write it, and for each word the positions (in ``timeline.words``) it shows.

    With ``config.digits`` the numbers written in words become one word in digits, never across two scenes.
    """
    if not config.digits:
        return timeline, [(n,) for n in range(len(timeline.words))]
    scenes = []
    sources: list[tuple[int, ...]] = []
    offset = 0
    for scene in timeline.scenes:
        merged = merge_numbers(scene.words)
        sources += [tuple(offset + i for i in word.source_indices) for word in merged]
        scenes.append(scene.model_copy(update={"words": merged}))
        offset += len(scene.words)
    return timeline.model_copy(update={"scenes": scenes}), sources


@dataclass(frozen=True)
class Opening:
    """The first scene as the captions show it: its words, and when the scene ends."""

    words: list[WordTiming]
    end: float


def opening_of(timeline: Timeline) -> Opening | None:
    """The first scene of the timeline (None without a first scene or without a word to show)."""
    if not timeline.scenes:
        return None
    first = timeline.scenes[0]
    words = [w for w in first.words if not _AUDIO_TAG.match(w.text.strip()) and _clean(w.text)]
    if not words:
        return None
    return Opening(words, max(first.start + first.duration, words[-1].end))


#: Lines the sentence of the first scene may take, and how much the font may shrink before a warning is given.
MAX_OPENING_LINES = 3
MIN_OPENING_SCALE = 0.7
#: Width of one bold capital letter of the caption font, as a share of the font size (a safe, rounded estimate: the
#: highlighted word is a little wider). Wrapping is done here, not by the player, so the line count is known.
CAP_WIDTH = 0.72
#: Side margins of the ``Default`` style (``_header``), taken off the width of the screen.
SIDE_MARGINS = 120
#: Share of the width left for the text: the platforms' buttons and the rounding above leave some air.
USABLE_WIDTH = 0.92


@dataclass(frozen=True)
class OpeningLayout:
    lines: list[list[int]]  # indexes of the words, line by line
    font_size: int
    #: French warning when the sentence does not fit in 3 lines even at the smallest font; None otherwise.
    warning: str | None


def _wrap(lengths: list[float], chars_per_line: int, space: float = 1) -> list[list[int]]:
    lines: list[list[int]] = [[]]
    used = 0.0
    for i, length in enumerate(lengths):
        needed = length + (space if lines[-1] else 0)
        if lines[-1] and used + needed > chars_per_line:
            lines.append([])
            used = 0
            needed = length
        lines[-1].append(i)
        used += needed
    return lines


def opening_layout(
    words: list[WordTiming], config: CaptionsConfig, size: tuple[int, int], keys: set[int] | None = None
) -> OpeningLayout:
    """Cut the sentence of the first scene in at most 3 lines, shrinking the font a little when it is long.

    The sentence is never cut: when it does not fit even at 70 % of the font, it stays whole (the lines are as many
    as needed) and a warning says so.
    """
    keys = keys or set()
    available = (size[0] - SIDE_MARGINS) * USABLE_WIDTH
    font = config.font_size
    smallest = int(config.font_size * MIN_OPENING_SCALE)
    while True:
        lengths = [_length(w.text, config, font, i in keys) for i, w in enumerate(words)]
        # A « ? » or « : » that French writes apart stays on the line of its word, never alone on the next one.
        groups: list[list[int]] = []
        for i, word in enumerate(words):
            if groups and not any(c.isalnum() for c in word.text):
                groups[-1].append(i)
            else:
                groups.append([i])
        space = _space(config, font)
        sizes = [sum(lengths[i] for i in group) + space * (len(group) - 1) for group in groups]
        wrapped = _wrap(sizes, max(1, int(available / (CAP_WIDTH * font))), space)
        lines = [[i for g in line for i in groups[g]] for line in wrapped]
        if len(lines) <= MAX_OPENING_LINES or font <= smallest:
            break
        font = max(smallest, font - 4)
    warning = None
    if len(lines) > MAX_OPENING_LINES:
        warning = (
            f"scène 1 : la phrase d'accroche tient en {len(lines)} lignes, même avec une police réduite "
            f"(3 au plus). Raccourcissez-la."
        )
    return OpeningLayout(lines, font, warning)


def _space(config: CaptionsConfig, font_size: int) -> float:
    """The room a space takes, in the unit of ``_length``."""
    return text_width(" ", font_size, config.font) / (CAP_WIDTH * font_size) if config.font == "Titan One" else 1


def _length(word: str, config: CaptionsConfig, font_size: int, key: bool) -> float:
    """The room a word takes, counted in capital letters of ``CAP_WIDTH``.

    A key word in its own font and a Titan One word are measured in pixels: counting one capital per letter of
    Titan One, much narrower, put a 12-word accroche on 4 or 5 lines (#442).
    """
    if key and config.emphasis_font:
        width = key_width(_as_written(word), config.emphasis_font, _key_ass_size(config, font_size))
    elif config.font == "Titan One":
        return text_width(_clean(word), font_size, config.font) / (CAP_WIDTH * font_size)
    else:
        return len(_clean(word))
    return math.ceil(width / (CAP_WIDTH * font_size))


def _key_ass_size(config: CaptionsConfig, font_size: int) -> int:
    return key_size(config.emphasis_font, ass_size(config.font, font_size))


def opening_problems(timeline: Timeline, config: CaptionsConfig, size: tuple[int, int]) -> list[str]:
    """What is wrong with the first scene's sentence on screen (French, never blocking)."""
    opening = opening_of(displayed(timeline, config)[0])
    if opening is None:
        return []
    layout = opening_layout(opening.words, config, size)
    return [layout.warning] if layout.warning else []


def group_lines(
    words: list[WordTiming], max_words: int, max_chars: int, lines: int = 1, starts: frozenset[int] = frozenset()
) -> list[list[list[WordTiming]]]:
    """Cut the word list into groups shown together, and each group into its lines: the only place that decides.

    ``max_words`` and ``max_chars`` are per line. A word that does not fit goes to the next line, and only opens a
    new group when the ``lines`` of this one are taken (#408). A sentence end always closes the group; a comma, a
    semicolon or a colon ends the line. A word is never cut: one longer than ``max_chars`` has a line of its own.

    ``starts``: ``id`` of the words that open a scene. Such a word may finish the current line, never open a second
    one: a group does not spread over two scenes further than a single line would.
    """
    groups: list[list[list[WordTiming]]] = []
    current: list[list[WordTiming]] = []
    ended = False  # the line was closed by a comma: the next word starts another one
    for word in words:
        if current:
            line = [*current[-1], word]
            if ended or len(line) > max_words or len(" ".join(w.text for w in line)) > max_chars:
                if len(current) < lines and id(word) not in starts:
                    current.append([])
                else:
                    groups.append(current)
                    current = []
        current = current or [[]]
        current[-1].append(word)
        ended = word.text.endswith(_LINE_BREAKERS)
        if word.text.endswith(_GROUP_BREAKERS):
            groups.append(current)
            current, ended = [], False
    if current:
        groups.append(current)
    return groups


def group_words(
    words: list[WordTiming], max_words: int, max_chars: int, lines: int = 1, starts: frozenset[int] = frozenset()
) -> list[list[WordTiming]]:
    """The groups of :func:`group_lines`, each as a flat list of words."""
    return [[w for line in group for w in line] for group in group_lines(words, max_words, max_chars, lines, starts)]


def scene_starts(timeline: Timeline) -> frozenset[int]:
    """``id`` of the first shown word of each scene of ``timeline``."""
    found = set()
    for scene in timeline.scenes:
        first = next((w for w in scene.words if not _AUDIO_TAG.match(w.text.strip())), None)
        if first is not None:
            found.add(id(first))
    return frozenset(found)


_AUDIO_TAG = re.compile(r"^\[[^\]]*\]$")


#: From this length a word is what makes its group long: the advice is about the word, else about the voice.
LONG_WORD_CHARS = 14


@dataclass(frozen=True)
class GroupSpeed:
    """How fast one group of words must be read."""

    scene: int
    group: int
    text: str
    chars: int
    seconds: float
    cps: float


@dataclass(frozen=True)
class ReadingSpeedIssue:
    """The groups of one scene that stay on screen too briefly for their length (never blocking)."""

    scene: int
    #: The fastest of them.
    worst: GroupSpeed
    count: int
    limit: float

    @property
    def message(self) -> str:
        groups = "1 groupe se lit" if self.count == 1 else f"{self.count} groupes se lisent"
        long_word = any(len(word) >= LONG_WORD_CHARS for word in self.worst.text.split())
        advice = (
            "Remplacez le mot long par un mot plus court, ou raccourcissez la phrase."
            if long_word
            else "La voix va vite ici : ralentissez-la (réglage de la vitesse de la voix)."
        )
        return (
            f"scène {self.scene + 1} : {groups} trop vite (jusqu'à {self.worst.cps:.0f} caractères par seconde, "
            f"limite {self.limit:g}), surtout « {self.worst.text} ». {advice}"
        )


def group_cps(chars: int, seconds: float) -> float:
    """Characters per second of a group (infinite for a group that has no time on screen)."""
    return chars / seconds if seconds > 0 else float("inf")


def group_speeds(timeline: Timeline, config: CaptionsConfig) -> list[GroupSpeed]:
    """The reading speed of every group of words, from the real timings (same groups as the ASS file).

    A group is on screen from its first word to the start of the next group (or its last word's end), the
    duration :func:`build_ass` uses. Audio tags and the punctuation that is not displayed do not count.
    """
    timeline = displayed(timeline, config)[0]  # what is read on screen
    scene_of: dict[int, int] = {}
    words: list[WordTiming] = []
    speeds: list[GroupSpeed] = []
    opening = opening_of(timeline)
    if opening is not None:
        # The whole sentence is on screen for the whole scene (#191): one group, over the duration of the scene.
        shown = " ".join(_clean(w.text) for w in opening.words)
        speeds.append(GroupSpeed(0, 0, shown, len(shown), round(opening.end, 2), group_cps(len(shown), opening.end)))
    for scene in timeline.scenes:
        if opening is not None and scene.index == 0:
            continue
        for word in scene.words:
            if _AUDIO_TAG.match(word.text.strip()):
                continue
            scene_of[id(word)] = scene.index
            words.append(word)
    starts = scene_starts(timeline)
    groups = group_words(words, config.words_per_group, config.max_chars_per_group, config.lines, starts)
    for g, group in enumerate(groups):
        end = groups[g + 1][0].start if g + 1 < len(groups) else group[-1].end
        shown = " ".join(_clean(w.text) for w in group if _clean(w.text))
        if shown:
            seconds = end - group[0].start
            speeds.append(
                GroupSpeed(
                    scene_of[id(group[0])], g, shown, len(shown), round(seconds, 2), group_cps(len(shown), seconds)
                )
            )
    return speeds


def reading_speed(timeline: Timeline, config: CaptionsConfig) -> list[ReadingSpeedIssue]:
    """One warning per scene with groups read faster than ``config.max_cps`` (none with ``warn_reading`` off)."""
    if not config.warn_reading:
        return []
    fast: dict[int, list[GroupSpeed]] = {}
    for speed in group_speeds(timeline, config):
        if speed.cps > config.max_cps:
            fast.setdefault(speed.scene, []).append(speed)
    return [
        ReadingSpeedIssue(scene, max(speeds, key=lambda s: s.cps), len(speeds), config.max_cps)
        for scene, speeds in sorted(fast.items())
    ]


def build_ass(
    words: list[WordTiming],
    config: CaptionsConfig,
    size: tuple[int, int],
    emphasized: set[int] | None = None,
    opening: Opening | None = None,
    starts: frozenset[int] = frozenset(),
) -> str:
    """Return the full ASS document for ``words``.

    ``emphasized``: indexes in ``words`` of the key words of the scenes: they are written in their own font.
    ``opening``: the first scene. Its whole sentence is shown from the first instant to the end of the scene (one
    event at a time, the spoken word highlighted); the groups of words start at the second scene.
    ``starts``: see :func:`scene_starts`.
    """
    emphasized = emphasized or set()
    position = {id(word): n for n, word in enumerate(words)}
    events: list[str] = []
    rest = words
    opening_font = None
    if opening is not None:
        keys = {i for i, w in enumerate(opening.words) if position.get(id(w), -1) in emphasized}
        opening_font = opening_layout(opening.words, config, size, keys).font_size
        in_opening = {id(w) for w in opening.words}
        rest = [w for w in words if id(w) not in in_opening]
        events += _opening_events(opening, config, size, emphasized, position)
    sizes: set[int] = set()
    cut = group_lines(rest, config.words_per_group, config.max_chars_per_group, config.lines, starts)
    groups = [[w for line in group for w in line] for group in cut]
    for g, group in enumerate(groups):
        # A group stays on screen until the next group starts (no flicker in between).
        group_end = groups[g + 1][0].start if g + 1 < len(groups) else group[-1].end
        for i, word in enumerate(group):
            start = word.start
            end = group[i + 1].start if i + 1 < len(group) else group_end
            if end <= start:
                continue
            keys = {j for j, w in enumerate(group) if position[id(w)] in emphasized}
            order = iter(range(len(group)))
            lines = [[next(order) for _ in line] for line in cut[g]]
            # A style of its own for a group too wide for the screen: ``{\r}`` comes back to the style of the event.
            font = _group_font(cut[g], config, size, keys)
            if font != config.font_size:
                sizes.add(font)
            style = "Default" if font == config.font_size else f"Size{font}"
            big = _key_ass_size(config, font)
            rendered = [_word(w.text, config, current=j == i, key=j in keys, size=big) for j, w in enumerate(group)]
            # The first word of a group "pops" in.
            pop = r"{\fscx80\fscy80\t(0,80,\fscx100\fscy100)}" if i == 0 else ""
            events += _events(start, end, style, font, lines, rendered, keys, pop, config, size)
    return _header(config, size, opening_font, sorted(sizes)) + "\n".join(events) + "\n"


def _events(
    start: float,
    end: float,
    style: str,
    font: int,
    lines: list[list[int]],
    rendered: list[str],
    keys: set[int],
    pop: str,
    config: CaptionsConfig,
    size: tuple[int, int],
) -> list[str]:
    """The ``Dialogue`` lines showing ``lines`` of words from ``start`` to ``end``.

    Without a key word in its own font, one event holds all the lines. With one, libass would make its line as tall as
    the biggest font and move the words around it: each line is then its own event, placed (``\\pos``) so that the
    baseline of every other word stays exactly where it is without a key word.
    """
    head = f"Dialogue: 0,{format_time(start)},{format_time(end)},{style},,0,0,0,,"
    if not keys or not config.emphasis_font:
        events = [head + pop + r"\N".join(" ".join(rendered[j] for j in line) for line in lines)]
    else:
        main = ass_size(config.font, font)
        big = _key_ass_size(config, font)
        events = []
        raised = _raises(lines, rendered, keys, main, big)
        for row, line in enumerate(lines):
            below = len(lines) - 1 - row
            y = size[1] - config.margin_v - below * main - raised[row]
            if keys.intersection(line):
                y += round(max(0.0, descent(config.emphasis_font, big) - descent(config.font, main)))
            text = rendered[line[0]]
            for previous, j in pairwise(line):
                if previous in keys and j in keys:  # one run of the font, the space included
                    text = text.removesuffix("{\\r}") + " " + rendered[j].removeprefix(_key_tags(config, big))
                else:
                    text += " " + rendered[j]
            events.append(f"{head}{{\\an2\\pos({size[0] // 2},{y})}}{pop}{text}")
    for event in events:
        _check_event(event)
    return events


#: Room the letters take above and under the baseline, as shares of the ASS size, measured on libass renders (#477):
#: the capitals of the main font; the calligraphy (higher with an accented capital); its tails or their absence.
_PLAIN_TOP, _KEY_TOP, _KEY_TOP_ACCENT, _KEY_TAIL, _KEY_FLAT = 0.88, 0.57, 0.69, 0.21, 0.04
_TAILS = re.compile(r"[fgjpqyzçGJQY(),;]")
_ASS_TAGS = re.compile(r"\{[^}]*\}")


def _raises(lines: list[list[int]], rendered: list[str], keys: set[int], main: int, big: int) -> list[int]:
    """How far up each line must go so that no calligraphy below it touches it. The last one never moves."""
    raised = [0] * len(lines)
    for row in range(len(lines) - 2, -1, -1):
        upper, lower = lines[row], lines[row + 1]
        extra = 0.0
        if keys.intersection(lower):  # a calligraphy above plain words leaves every line where it is (#376)
            written = " ".join(_ASS_TAGS.sub("", rendered[j]) for j in lower if j in keys)
            accented = any(c.isupper() and not c.isascii() for c in written)
            top = max(_PLAIN_TOP * main, (_KEY_TOP_ACCENT if accented else _KEY_TOP) * big)
            tail = _KEY_FLAT * big
            written = " ".join(_ASS_TAGS.sub("", rendered[j]) for j in upper if j in keys)
            if _TAILS.search(written):
                tail = _KEY_TAIL * big
            extra = max(0.0, top + tail + 2 - main)
        raised[row] = raised[row + 1] + round(extra)
    return raised


def _group_font(lines: list[list[WordTiming]], config: CaptionsConfig, size: tuple[int, int], keys: set[int]) -> int:
    """The font size of one group: smaller only when a line of two would not fit the width (#315)."""
    own = keys if config.emphasis_font else set()
    if config.lines == 1 and not own:
        return config.font_size  # as before: the captions of the existing videos do not change
    widest = 0.0
    first = 0  # position in the group of the first word of the line
    for line in lines:
        base = [
            key_width(_as_written(w.text), config.emphasis_font, _key_ass_size(config, config.font_size))
            if first + j in own
            else text_width(_clean(w.text), config.font_size, config.font)
            for j, w in enumerate(line)
        ]
        # The spoken word grows: the widest case is the longest plain word of the line being highlighted.
        growth = max(
            (base[j] * (config.highlight_scale / 100 - 1) for j in range(len(line)) if first + j not in keys),
            default=0.0,
        )
        widest = max(widest, sum(base) + growth + text_width(" ", config.font_size, config.font) * (len(line) - 1))
        first += len(line)
    available = size[0] - SIDE_MARGINS
    return config.font_size if widest <= available else int(config.font_size * available / widest)


def height_problem(config: CaptionsConfig, size: tuple[int, int]) -> str | None:
    """Two lines grow upwards from ``margin_v``: warn when they reach the upper half of the screen (#315)."""
    if config.lines == 1 or config.margin_v + 2 * 1.2 * config.font_size <= size[1] / 2:
        return None
    return "Sous-titres trop hauts pour la zone des boutons : baissez la marge ou la taille de la police."


def _opening_events(
    opening: Opening,
    config: CaptionsConfig,
    size: tuple[int, int],
    emphasized: set[int],
    position: dict[int, int],
) -> list[str]:
    """One event per spoken word: the whole sentence, in at most 3 lines, with the spoken word highlighted.

    Only one event is active at a time, the first one from 0 s (the sentence is readable on the very first frame), the
    last one up to the end of the scene, where the groups of words of the next scene take over.
    """
    keys = {i for i, w in enumerate(opening.words) if position.get(id(w), -1) in emphasized}
    layout = opening_layout(opening.words, config, size, keys)
    events: list[str] = []
    big = _key_ass_size(config, layout.font_size)
    for i, word in enumerate(opening.words):
        start = 0.0 if i == 0 else word.start
        end = opening.words[i + 1].start if i + 1 < len(opening.words) else opening.end
        if end <= start:
            continue
        rendered = [_word(w.text, config, current=j == i, key=j in keys, size=big) for j, w in enumerate(opening.words)]
        # A smaller font is a style of its own: ``{\r}`` after the highlighted word goes back to the style of the event.
        style = "Opening" if layout.font_size != config.font_size else "Default"
        events += _events(start, end, style, layout.font_size, layout.lines, rendered, keys, "", config, size)
    return events


def _check_event(event: str) -> None:
    """Refuse an event line holding a control character.

    An ASS tag such as ``\\r`` written in a non-raw Python string becomes a carriage return: it cuts the
    ``Dialogue:`` line in two, libass shows the dangling ``{`` and drops the rest of the line (ticket #92).
    """
    bad = sorted({f"U+{ord(c):04X}" for c in event if ord(c) < 32 or ord(c) == 127})
    if bad:
        raise ValueError(
            f"Sous-titres : caractère de contrôle ({', '.join(bad)}) dans une ligne ASS : {event[:80]!r}. "
            "Une balise ASS (\\r, \\c, \\t…) a sans doute été écrite dans une chaîne Python non brute."
        )


def _clean(word: str) -> str:
    return _as_written(word).upper()


def _as_written(word: str) -> str:
    text = word.strip().rstrip(_STRIPPED)
    # "{", "}" and "\" have a meaning in ASS: drop them from spoken text, with any control character.
    text = text.replace("\\", "").replace("{", "").replace("}", "")
    return "".join(c for c in text if ord(c) >= 32 and ord(c) != 127)


def _key_tags(config: CaptionsConfig, size: int) -> str:
    """The key word (#376): its own font, white, fixed; ``\\r`` first cancels the pop of the group."""
    return rf"{{\r\fn{config.emphasis_font}\fs{size}\b0\c&HFFFFFF&}}"


def _word(word: str, config: CaptionsConfig, *, current: bool, key: bool, size: int = 0) -> str:
    """One word of a group. The key word is told apart by its font alone: same look before, while and after."""
    if key:
        if not config.emphasis_font:
            return _clean(word)
        return rf"{_key_tags(config, size)}{_as_written(word)}{{\r}}"
    return _highlight(word, config) if current else _clean(word)


def _highlight(word: str, config: CaptionsConfig) -> str:
    scale = config.highlight_scale
    return rf"{{\c{config.highlight_color}\fscx{scale}\fscy{scale}}}{_clean(word)}{{\r}}"


def _header(
    config: CaptionsConfig, size: tuple[int, int], opening_font: int | None = None, sizes: list[int] | None = None
) -> str:
    width, height = size

    def style(name: str, font_size: int) -> str:
        return (
            f"Style: {name},{config.font},{ass_size(config.font, font_size)},"
            "&H00FFFFFF,&H000000FF,&H00000000,&H80000000,"
            f"{ass_bold(config.font)},0,0,0,100,100,0,0,1,{config.outline},2,2,60,60,{config.margin_v},1\n"
        )

    reduced = "".join(style(f"Size{n}", n) for n in sizes or [])
    return (
        "[Script Info]\n"
        "Title: Kinetic Captions\n"
        "ScriptType: v4.00+\n"
        "WrapStyle: 0\n"
        "ScaledBorderAndShadow: yes\n"
        f"PlayResX: {width}\n"
        f"PlayResY: {height}\n"
        "\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        + style("Default", config.font_size)
        + (style("Opening", opening_font) if opening_font and opening_font != config.font_size else "")
        + reduced
        + "\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )


def format_time(seconds: float) -> str:
    """Format seconds as an ASS timestamp (h:mm:ss.cc)."""
    centis = max(0, round(seconds * 100))
    h, rest = divmod(centis, 360_000)
    m, rest = divmod(rest, 6_000)
    s, cs = divmod(rest, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"
