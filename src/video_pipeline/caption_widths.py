"""Advance widths of Montserrat ExtraBold (per 1000 units of the em), to fit two lines of captions (#315).

Read once from ``assets/fonts``: no image library is needed at run time. Another caption font only makes the fit
approximate.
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


def text_width(text: str, font_size: float) -> float:
    """Width in pixels of ``text`` in capitals at ``font_size`` (accents do not change a width)."""
    base = "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))
    return sum(_WIDTHS.get(c, _UNKNOWN) for c in base) * font_size * _EM_PER_SIZE / 1000
