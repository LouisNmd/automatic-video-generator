"""Kinetic "meme" captions (ASS) built from the voice-over word timings.

Words are shown in small groups (2-3 words). The word being spoken is
highlighted and slightly enlarged, the others stay white. Timings come from
the TTS engine, so no transcription (Whisper) is needed.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from loguru import logger

from .config import CaptionsConfig, Settings
from .effects import key_words
from .timeline import Timeline, WordTiming

# Punctuation that ends a caption group (the next word starts a new group).
_GROUP_BREAKERS = (".", "!", "?", ",", ";", ":", "…")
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
        title: str | None = None,
    ) -> Path:
        """``scenes``: the scenes of ``script.json`` (raw), whose ``emphasis`` word is shown apart.

        ``title``: the video's title, written at the top during the hook (None = no title on screen).
        """
        emphasized, _warnings = key_words(scenes or [], timeline)
        content = build_ass(
            timeline.words, self.settings.captions, self.settings.assembler.size, set(emphasized.values()), title
        )
        output_path.write_text(content, encoding="utf-8")
        logger.info(f"Captions saved to {output_path}")
        for issue in reading_speed(timeline, self.settings.captions):
            logger.warning(f"Sous-titres : {issue.message}")
        return output_path


def group_words(words: list[WordTiming], max_words: int, max_chars: int) -> list[list[WordTiming]]:
    """Cut the word list into short groups, breaking after punctuation."""
    groups: list[list[WordTiming]] = []
    current: list[WordTiming] = []
    for word in words:
        chars = sum(len(w.text) + 1 for w in current) + len(word.text)
        if current and (len(current) >= max_words or chars > max_chars):
            groups.append(current)
            current = []
        current.append(word)
        if word.text.endswith(_GROUP_BREAKERS):
            groups.append(current)
            current = []
    if current:
        groups.append(current)
    return groups


_AUDIO_TAG = re.compile(r"^\[[^\]]*\]$")


@dataclass(frozen=True)
class ReadingSpeedIssue:
    """A caption group that stays on screen too briefly for its length (never blocking)."""

    scene: int
    group: int
    text: str
    chars: int
    seconds: float
    cps: float
    limit: float

    @property
    def message(self) -> str:
        return (
            f"scène {self.scene + 1}, groupe « {self.text} » : {self.cps:.0f} caractères par seconde "
            f"(limite {self.limit:g}), difficile à lire. Allongez la phrase ou raccourcissez-la."
        )


def group_cps(chars: int, seconds: float) -> float:
    """Characters per second of a group (infinite for a group that has no time on screen)."""
    return chars / seconds if seconds > 0 else float("inf")


def reading_speed(timeline: Timeline, config: CaptionsConfig) -> list[ReadingSpeedIssue]:
    """Groups of words read faster than ``config.max_cps``, from the real timings (same groups as the ASS file).

    A group is on screen from its first word to the start of the next group (or its last word's end), the
    duration :func:`build_ass` uses. Audio tags and the punctuation that is not displayed do not count.
    """
    scene_of: dict[int, int] = {}
    words: list[WordTiming] = []
    for scene in timeline.scenes:
        for word in scene.words:
            if _AUDIO_TAG.match(word.text.strip()):
                continue
            scene_of[id(word)] = scene.index
            words.append(word)
    groups = group_words(words, config.words_per_group, config.max_chars_per_group)
    issues: list[ReadingSpeedIssue] = []
    for g, group in enumerate(groups):
        end = groups[g + 1][0].start if g + 1 < len(groups) else group[-1].end
        shown = " ".join(_clean(w.text) for w in group if _clean(w.text))
        seconds = end - group[0].start
        cps = group_cps(len(shown), seconds)
        if shown and cps > config.max_cps:
            issues.append(
                ReadingSpeedIssue(scene_of[id(group[0])], g, shown, len(shown), round(seconds, 2), cps, config.max_cps)
            )
    return issues


def build_ass(
    words: list[WordTiming],
    config: CaptionsConfig,
    size: tuple[int, int],
    emphasized: set[int] | None = None,
    title: str | None = None,
) -> str:
    """Return the full ASS document for ``words``.

    ``emphasized``: indexes in ``words`` of the key words of the scenes: they get their own colour and size.
    ``title``: shown at the top for ``config.title_seconds`` from the first instant, in the platforms' safe area.
    """
    emphasized = emphasized or set()
    position = {id(word): n for n, word in enumerate(words)}
    events: list[str] = []
    groups = group_words(words, config.words_per_group, config.max_chars_per_group)
    for g, group in enumerate(groups):
        # A group stays on screen until the next group starts (no flicker in between).
        group_end = groups[g + 1][0].start if g + 1 < len(groups) else group[-1].end
        for i, word in enumerate(group):
            start = word.start
            end = group[i + 1].start if i + 1 < len(group) else group_end
            if end <= start:
                continue
            text = " ".join(
                _word(w.text, config, current=j == i, key=position[id(w)] in emphasized) for j, w in enumerate(group)
            )
            # The first word of a group "pops" in.
            if i == 0:
                text = r"{\fscx80\fscy80\t(0,80,\fscx100\fscy100)}" + text
            event = f"Dialogue: 0,{format_time(start)},{format_time(end)},Default,,0,0,0,,{text}"
            _check_event(event)
            events.append(event)
    shown = printable_title(title or "")
    if shown:
        event = f"Dialogue: 1,{format_time(0)},{format_time(config.title_seconds)},Title,,0,0,0,,{shown}"
        _check_event(event)
        events.append(event)
    return _header(config, size) + "\n".join(events) + "\n"


def printable_title(title: str) -> str:
    """The title as the caption font can draw it: no emoji or symbol, no ASS control character, one line.

    A title ends with an emoji (``validate_script``); Montserrat has none, libass would draw an empty box.
    """
    drawn = unicodedata.normalize("NFC", title)
    kept = [
        c
        for c in drawn
        if c not in "{}\\\ufe0f"
        and unicodedata.category(c) not in {"Cs", "Cf", "Cn", "Cc"}
        # Emoji and pictographs live above U+2000; the symbols of Latin text (° ©) are below and drawn by the font.
        and not (unicodedata.category(c) in {"So", "Sk"} and ord(c) >= 0x2000)
    ]
    return " ".join("".join(kept).split())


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
    text = word.strip().rstrip(_STRIPPED).upper()
    # "{", "}" and "\" have a meaning in ASS: drop them from spoken text, with any control character.
    text = text.replace("\\", "").replace("{", "").replace("}", "")
    return "".join(c for c in text if ord(c) >= 32 and ord(c) != 127)


def _word(word: str, config: CaptionsConfig, *, current: bool, key: bool) -> str:
    """One word of a group: the key word keeps its own colour and size, and « pops » when it is spoken."""
    if not key:
        return _highlight(word, config) if current else _clean(word)
    scale = config.emphasis_scale
    pop = rf"{{\c{config.emphasis_color}\fscx{scale - 25}\fscy{scale - 25}\t(0,90,\fscx{scale}\fscy{scale})}}"
    # Before it is spoken it already shows its colour at the normal size; spoken, it grows with a small pop.
    if current:
        return rf"{pop}{_clean(word)}{{\r}}"
    return rf"{{\c{config.emphasis_color}}}{_clean(word)}{{\r}}"


def _highlight(word: str, config: CaptionsConfig) -> str:
    scale = config.highlight_scale
    return rf"{{\c{config.highlight_color}\fscx{scale}\fscy{scale}}}{_clean(word)}{{\r}}"


def _header(config: CaptionsConfig, size: tuple[int, int]) -> str:
    width, height = size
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
        f"Style: Default,{config.font},{config.font_size},&H00FFFFFF,&H000000FF,&H00000000,&H80000000,"
        f"-1,0,0,0,100,100,0,0,1,{config.outline},2,2,60,60,{config.margin_v},1\n"
        f"Style: Title,{config.font},{config.title_font_size},&H00FFFFFF,&H000000FF,&H00000000,&H80000000,"
        f"-1,0,0,0,100,100,0,0,1,{config.outline},2,8,80,80,{config.title_margin_v},1\n"
        "\n"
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
