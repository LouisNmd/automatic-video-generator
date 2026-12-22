"""Metrics of the shipped caption fonts (per 1000 units of the em).

Read once from ``assets/fonts``: no image library is needed at run time. A font dropped by hand is measured as
Montserrat, which only makes the fit of two lines approximate.
"""

from __future__ import annotations

import unicodedata

_BY_WIDTH = {
    "'": 242,
    "’:.,": 283,
    " ": 291,
    "!": 301,
    "I": 339,
    "()": 369,
    "-": 388,
    "1": 405,
    '"': 462,
    "J": 557,
    "?": 597,
    "2": 599,
    "3": 603,
    "«»": 605,
    "5": 607,
    "L": 610,
    "7": 632,
    "T": 635,
    "F": 642,
    "S$": 647,
    "69": 649,
    "8": 669,
    "E": 672,
    "Z": 679,
    "0": 685,
    "Y": 693,
    "4": 700,
    "C": 730,
    "PX": 737,
    "R": 740,
    "K": 752,
    "V": 766,
    "B": 769,
    "G": 770,
    "AU": 786,
    "HN": 806,
    "€": 819,
    "D": 826,
    "OQ": 846,
    "…": 858,
    "%": 897,
    "M": 954,
    "Æ": 1099,
    "Œ": 1142,
    "W": 1184,
}
_WIDTHS = {char: width for chars, width in _BY_WIDTH.items() for char in chars}
_UNKNOWN = 900
#: libass sizes a font by its ascender + descender (968 + 251), not by its em.
_EM_PER_SIZE = 1000 / 1219


_TITAN = {
    " ": 225,
    "'": 261,
    "’": 274,
    ":.,": 293,
    "!": 332,
    "I": 359,
    "J": 410,
    "()": 450,
    "1": 453,
    '"': 522,
    "7": 539,
    "L": 544,
    "-": 553,
    "F": 586,
    "?": 599,
    "3": 609,
    "E": 610,
    "5": 611,
    "2": 614,
    "4": 618,
    "€": 625,
    "Z": 627,
    "T": 651,
    "S": 654,
    "C": 656,
    "8": 659,
    "69": 662,
    "$": 664,
    "G": 674,
    "»": 694,
    "Y": 698,
    "B": 705,
    "P": 707,
    "K": 709,
    "«R": 716,
    "X": 721,
    "0U": 726,
    "VH": 727,
    "D": 731,
    "N": 734,
    "A": 738,
    "Q": 746,
    "O": 756,
    "M": 880,
    "…": 948,
    "%": 975,
    "Æ": 1004,
    "W": 1016,
    "Œ": 1024,
}
_TITAN_WIDTHS = {char: width for chars, width in _TITAN.items() for char in chars}

#: libass sizes a font by the height of its Windows metrics. These give Titan One the same size of letters as
#: Montserrat ExtraBold (1145 units against 1562), so that ``captions.font_size`` keeps its meaning.
_SIZE_SCALE = {"Titan One": 1145 / 1562}
#: Fonts with a single weight: ASS ``Bold`` would thicken and blur them.
_NO_BOLD = {"Titan One"}


def ass_size(font: str, font_size: int) -> int:
    """The size written in the ASS style for ``font_size`` of the settings."""
    return round(font_size * _SIZE_SCALE.get(font, 1.0))


def ass_bold(font: str) -> int:
    return 0 if font in _NO_BOLD else -1


def text_width(text: str, font_size: float, font: str = "Montserrat") -> float:
    """Width in pixels of ``text`` in capitals at ``font_size`` (accents do not change a width)."""
    base = "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))
    if font == "Titan One":
        # The measured height: ``ass_size`` × 1000 / 1145 = ``font_size`` × 1000 / 1562.
        return sum(_TITAN_WIDTHS.get(c, _UNKNOWN) for c in base) * font_size / 1562
    return sum(_WIDTHS.get(c, _UNKNOWN) for c in base) * font_size * _EM_PER_SIZE / 1000
