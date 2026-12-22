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

_PLAYBALL = {
    "'": 143,
    "’": 159,
    "j": 214,
    "i": 217,
    "l": 247,
    "t": 249,
    ",.": 271,
    "I": 280,
    ":": 284,
    " \xa0": 300,
    "r": 335,
    "f": 339,
    ";": 342,
    "1": 349,
    "!": 351,
    "ce": 358,
    '"': 373,
    "s": 378,
    "F": 380,
    "J": 389,
    "p": 394,
    "T": 399,
    "v": 404,
    "k": 411,
    "y": 425,
    "z": 426,
    "gn": 436,
    "h": 438,
    "b": 443,
    "x": 448,
    "ou": 449,
    "V": 450,
    "$/": 455,
    "q": 463,
    "a": 473,
    "d": 476,
    "-": 490,
    "P": 491,
    "S": 523,
    "7": 539,
    "?": 551,
    "X": 560,
    "2": 568,
    "EL": 570,
    ")": 575,
    "B": 581,
    "5": 582,
    "6": 583,
    "8": 587,
    "3": 600,
    "0R": 610,
    "9": 613,
    "(": 620,
    "æ": 621,
    "KN": 640,
    "€": 646,
    "…œ": 648,
    "*": 652,
    "m": 665,
    "%": 670,
    "«": 672,
    "w": 677,
    "CH": 680,
    "Z": 683,
    "Y": 684,
    "4": 688,
    "»": 693,
    "DU": 710,
    "+": 721,
    "G": 740,
    "A": 750,
    "_": 758,
    "Q": 763,
    "O": 783,
    "M": 840,
    "Æ": 977,
    "W": 1000,
    "Œ": 1118,
}
_PLAYBALL_WIDTHS = {char: width for chars, width in _PLAYBALL.items() for char in chars}

#: libass sizes a font by the height of its Windows metrics. These give Titan One the same size of letters as
#: Montserrat ExtraBold (1145 units against 1562), so that ``captions.font_size`` keeps its meaning.
_SIZE_SCALE = {"Titan One": 1145 / 1562}
#: Fonts with a single weight: ASS ``Bold`` would thicken and blur them.
_NO_BOLD = {"Titan One"}


def ass_size(font: str, font_size: int) -> int:
    """The size written in the ASS style for ``font_size`` of the settings."""
    return round(font_size * _SIZE_SCALE.get(font, 1.0))


#: The key word in its own font (#376): its ASS size as a share of the one of the other words. Playball's small
#: letters (400 units of 1450) at twice the size reach 90 % of the capitals of Titan One, and its ascenders stay
#: within the line pitch.
_KEY_SCALE = {"Playball": 2.0}
#: Share of the size under the baseline (usWinDescent / (usWinAscent + usWinDescent)).
_DESCENT = {"Titan One": 175 / 1145, "Montserrat": 251 / 1219, "Playball": 400 / 1450}


def key_size(key_font: str, main_ass_size: int) -> int:
    """The ASS size of the key word beside words of ``main_ass_size``."""
    return round(main_ass_size * _KEY_SCALE.get(key_font, 1.0))


def descent(font: str, size: int) -> float:
    """Pixels between the baseline and the bottom of the line box for ``font`` at the ASS ``size``."""
    return size * _DESCENT.get(font, _DESCENT["Montserrat"])


def key_width(text: str, key_font: str, size: int) -> float:
    """Width in pixels of ``text`` as written (not in capitals) at the ASS ``size`` of the key word font."""
    if key_font != "Playball":
        return text_width(text.upper(), size, key_font)
    return sum(_PLAYBALL_WIDTHS.get(c, _PLAYBALL_WIDTHS.get(_plain_char(c), 600)) for c in text) * size / 1450


def _plain_char(char: str) -> str:
    return unicodedata.normalize("NFD", char)[0]


def ass_bold(font: str) -> int:
    return 0 if font in _NO_BOLD else -1


def text_width(text: str, font_size: float, font: str = "Montserrat") -> float:
    """Width in pixels of ``text`` in capitals at ``font_size`` (accents do not change a width)."""
    base = "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))
    if font == "Titan One":
        # The measured height: ``ass_size`` × 1000 / 1145 = ``font_size`` × 1000 / 1562.
        return sum(_TITAN_WIDTHS.get(c, _UNKNOWN) for c in base) * font_size / 1562
    return sum(_WIDTHS.get(c, _UNKNOWN) for c in base) * font_size * _EM_PER_SIZE / 1000
