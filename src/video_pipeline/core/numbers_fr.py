"""French numbers written in words, shown in digits in the captions (#304).

The voice keeps reading the words of the script (« mille neuf cent quarante-cinq » is read better than ``1945``);
only what is drawn on screen changes. Converted: cardinals of 10 and more, years, large numbers and percentages.
Kept in words: « un » to « neuf » (« un » is also an article), « zéro », ordinals, set phrases.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from .timeline import WordTiming

#: Silence (seconds) above which two words belong to two different ideas and are never merged.
MAX_GAP = 0.6
#: Set phrases that stay in words; the number is the first word of each. Add a line to protect another one.
EXCEPTIONS = (
    "cent fois",
    "cent pas",
    "mille fois",
    "mille feux",
    "mille et une",
    "deux mille et une",
    "quatre cents coups",
    "trente-six chandelles",
)
#: No-break space: between the thousands (from 10 000 on) and before « % ». In every font of the captions.
NBSP = "\u00a0"

_UNITS = {"un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7, "huit": 8, "neuf": 9}
_UNITS |= {"dix": 10, "onze": 11, "douze": 12, "treize": 13, "quatorze": 14, "quinze": 15, "seize": 16}
_TENS = {"vingt": 20, "trente": 30, "quarante": 40, "cinquante": 50, "soixante": 60}
_SCALES = {"million": 10**6, "millions": 10**6, "milliard": 10**9, "milliards": 10**9}
_EDGES = re.compile(r"^([«\"'(\[…\s-]*)(.*?)([»\"')\]…,;:.!?\s-]*)$", re.DOTALL)


class MergedWord(WordTiming):
    """A word as displayed, with the positions of the spoken words it stands for."""

    source_indices: tuple[int, ...]


@dataclass(frozen=True)
class Atom:
    text: str
    #: Position of the word it comes from.
    word: int


def split_words(word: str) -> tuple[str, str, str]:
    """Leading punctuation, the word itself, trailing punctuation (spaces before « ! » included)."""
    match = _EDGES.match(word.strip())
    assert match is not None  # every group may be empty
    lead, core, trail = match.groups()
    return lead, core, trail


def _atoms(words: Sequence[WordTiming], first: int) -> list[Atom]:
    """The words from ``first`` on, cut at the hyphens, up to the first punctuation or long silence."""
    atoms: list[Atom] = []
    for i in range(first, len(words)):
        lead, core, trail = split_words(words[i].text)
        if not core or (i > first and (lead or words[i].start - words[i - 1].end > MAX_GAP)):
            break
        atoms += [Atom(part.lower(), i) for part in core.split("-")]
        if trail:
            break
    return atoms


class Parser:
    """Recursive descent over the atoms: each method returns ``(value, next position)`` or None."""

    def __init__(self, atoms: list[Atom]) -> None:
        self.words = [a.text for a in atoms]

    def at(self, i: int) -> str:
        return self.words[i] if i < len(self.words) else ""

    def below_hundred(self, i: int) -> tuple[int, int] | None:
        word = self.at(i)
        if word == "quatre" and self.at(i + 1) in ("vingt", "vingts"):
            rest = self.below_twenty(i + 2)
            return (80 + rest[0], rest[1]) if rest else (80, i + 2)
        if word in _TENS:
            tens = _TENS[word]
            if self.at(i + 1) == "et":
                if self.at(i + 2) in ("un", "une"):
                    return tens + 1, i + 3
                if tens == 60 and self.at(i + 2) == "onze":
                    return 71, i + 3
                return tens, i + 1
            rest = self.below_twenty(i + 1) if tens == 60 else self.unit(i + 1, 2, 9)
            return (tens + rest[0], rest[1]) if rest else (tens, i + 1)
        return self.below_twenty(i)

    def unit(self, i: int, low: int, high: int) -> tuple[int, int] | None:
        value = _UNITS.get(self.at(i))
        return (value, i + 1) if value is not None and low <= value <= high else None

    def below_twenty(self, i: int) -> tuple[int, int] | None:
        if self.at(i) == "dix":
            rest = self.unit(i + 1, 7, 9)
            return (10 + rest[0], rest[1]) if rest else (10, i + 1)
        return self.unit(i, 1, 16)

    def below_thousand(self, i: int) -> tuple[int, int] | None:
        head = self.below_hundred(i)
        hundreds, j = 1, i
        if head and self.at(head[1]) in ("cent", "cents") and (2 <= head[0] <= 9 or 11 <= head[0] <= 19):
            hundreds, j = head
        if self.at(j) in ("cent", "cents"):
            rest = self.below_hundred(j + 1)
            return (hundreds * 100 + rest[0], rest[1]) if rest else (hundreds * 100, j + 1)
        return head

    def below_million(self, i: int) -> tuple[int, int] | None:
        head = self.below_thousand(i)
        thousands, j = 1, i
        if head and self.at(head[1]) == "mille" and head[0] >= 2:
            thousands, j = head
        if self.at(j) == "mille":
            rest = self.below_thousand(j + 1)
            return (thousands * 1000 + rest[0], rest[1]) if rest else (thousands * 1000, j + 1)
        return head

    def number(self, i: int = 0) -> tuple[int, int] | None:
        head = self.below_thousand(i)
        if head and self.at(head[1]) in _SCALES:
            total = head[0] * _SCALES[self.at(head[1])]
            rest = self.number(head[1] + 1)
            return (total + rest[0], rest[1]) if rest else (total, head[1] + 1)
        return self.below_million(i)


def format_number(value: int) -> str:
    """``1945`` (years and four-digit numbers stay whole), ``300 000`` from ten thousand on."""
    return str(value) if value < 10_000 else f"{value:,}".replace(",", NBSP)


def _is_ordinal(word: str) -> bool:
    return word.endswith(("ième", "ièmes"))


def _number_at(words: Sequence[WordTiming], first: int) -> tuple[str, int] | None:
    """The digits that replace the words starting at ``first``, and the position after them."""
    atoms = _atoms(words, first)
    parser = Parser(atoms)
    found = parser.number()
    if found is None:
        return None
    value, used = found
    # Never a part of a word (« mille-feuille »), nor the start of an ordinal (« vingt et unième »).
    if used < len(atoms) and atoms[used].word == atoms[used - 1].word:
        return None
    following = parser.at(used + 1) if parser.at(used) == "et" else parser.at(used)
    if _is_ordinal(following):
        return None
    percent = parser.at(used) == "pour" and parser.at(used + 1) == "cent"
    if percent:
        used += 2
    elif value < 10:
        return None
    text = format_number(value) + (f"{NBSP}%" if percent else "")
    return text, atoms[used - 1].word + 1


def _protected(words: Sequence[WordTiming]) -> set[int]:
    """Positions of every word of a set phrase: none of them is converted."""
    found: set[int] = set()
    for first in range(len(words)):
        atoms = _atoms(words, first)
        spoken = " ".join(a.text for a in atoms) + " "
        for phrase in EXCEPTIONS:
            plain = phrase.replace("-", " ")
            if spoken.startswith(plain + " "):
                found.update(a.word for a in atoms[: len(plain.split())])
    return found


def merge_numbers(words: Sequence[WordTiming]) -> list[MergedWord]:
    """``words`` with every number written out merged into one word in digits.

    The merged word starts with the first word it replaces and ends with the last one; the punctuation around them
    is kept. Other words pass as they are.
    """
    merged: list[MergedWord] = []
    protected = _protected(words)
    i = 0
    while i < len(words):
        found = None if i in protected else _number_at(words, i)
        if found is None:
            word = words[i]
            merged.append(MergedWord(text=word.text, start=word.start, end=word.end, source_indices=(i,)))
            i += 1
            continue
        digits, after = found
        lead, trail = split_words(words[i].text)[0], split_words(words[after - 1].text)[2]
        merged.append(
            MergedWord(
                text=f"{lead}{digits}{trail}",
                start=words[i].start,
                end=words[after - 1].end,
                source_indices=tuple(range(i, after)),
            )
        )
        i = after
    return merged
