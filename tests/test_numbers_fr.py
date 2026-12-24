"""Numbers in digits in the captions (#304)."""

from __future__ import annotations

from pathlib import Path

import pytest

from video_pipeline.core.config import CaptionsConfig
from video_pipeline.core.numbers_fr import merge_numbers
from video_pipeline.core.timeline import SceneTiming, Timeline, WordTiming
from video_pipeline.engines.montage.captions import displayed

EXAMPLES = [
    ("en mille neuf cent quarante-cinq", "en 1945"),
    ("en dix-sept cent quatre-vingt-neuf", "en 1789"),
    ("en deux mille vingt-six", "en 2026"),
    ("en mille huit cent douze", "en 1812"),
    ("en mille cinq cent quinze", "en 1515"),
    ("en mille neuf cent", "en 1900"),
    ("dix ans", "10 ans"),
    ("onze jours", "11 jours"),
    ("seize hommes", "16 hommes"),
    ("dix-sept rois", "17 rois"),
    ("dix neuf ans", "19 ans"),
    ("vingt ans", "20 ans"),
    ("vingt et un ans", "21 ans"),
    ("vingt-et-un ans", "21 ans"),
    ("vingt-deux ans", "22 ans"),
    ("trente-neuf jours", "39 jours"),
    ("quarante-cinq,", "45,"),
    ("cinquante et une fois", "51 fois"),
    ("soixante et onze", "71"),
    ("soixante-douze", "72"),
    ("soixante-dix-huit", "78"),
    ("soixante dix", "70"),
    ("quatre-vingts ans", "80 ans"),
    ("quatre-vingt-un", "81"),
    ("quatre-vingt-onze", "91"),
    ("quatre-vingt-dix-neuf", "99"),
    ("cent ans", "100 ans"),
    ("cent un dalmatiens", "101 dalmatiens"),
    ("deux cent un", "201"),
    ("deux cents un", "201"),
    ("les trois cents", "les 300"),
    ("trois cents mètres", "300 mètres"),
    ("neuf cent quatre-vingt-dix-neuf", "999"),
    ("mille ans", "1000 ans"),
    ("mille hommes et femmes", "1000 hommes et femmes"),
    ("trois mille soldats", "3000 soldats"),
    ("dix mille soldats", "10\u00a0000 soldats"),
    ("trois cent mille morts", "300\u00a0000 morts"),
    ("un million deux cent mille", "1\u00a0200\u00a0000"),
    ("deux millions de lettres", "2\u00a0000\u00a0000 de lettres"),
    ("un milliard", "1\u00a0000\u00a0000\u00a0000"),
    ("vingt pour cent", "20\u00a0%"),
    ("cent pour cent", "100\u00a0%"),
    ("cinq pour cent des gens", "5\u00a0% des gens"),
    ("« Trente » !", "« 30 » !"),
    ("il a douze ans.", "il a 12 ans."),
    ("un roi et une reine", "un roi et une reine"),
    ("deux frères", "deux frères"),
    ("neuf vies", "neuf vies"),
    ("zéro", "zéro"),
    ("le premier jour", "le premier jour"),
    ("le deuxième", "le deuxième"),
    ("au dix-huitième siècle", "au dix-huitième siècle"),
    ("le vingt et unième jour", "le vingt et unième jour"),
    ("la cent vingtième fois", "la cent vingtième fois"),
    ("cent fois plus", "cent fois plus"),
    ("mille fois non", "mille fois non"),
    ("les mille et une nuits", "les mille et une nuits"),
    ("les quatre cents coups", "les quatre cents coups"),
    ("à cent pas", "à cent pas"),
    ("un millefeuille et un mille-feuille", "un millefeuille et un mille-feuille"),
    ("des milliers de gens", "des milliers de gens"),
    ("un pour cent", "1\u00a0%"),
    ("vingt et personne", "20 et personne"),
    ("trois, quatre, cinq", "trois, quatre, cinq"),
    ("mille, neuf cents", "1000, 900"),
]


def timed(sentence: str) -> list[WordTiming]:
    """One word every half second; « » and ! stick to their neighbour, as the voice timings give them."""
    text = sentence.replace("« ", "«\u00a0").replace(" »", "\u00a0»").replace(" !", "\u00a0!")
    return [WordTiming(text=w, start=i * 0.5, end=i * 0.5 + 0.4) for i, w in enumerate(text.split(" "))]


def shown(sentence: str) -> str:
    text = " ".join(w.text for w in merge_numbers(timed(sentence)))
    return text.replace("«\u00a0", "« ").replace("\u00a0»", " »").replace("\u00a0!", " !")


@pytest.mark.parametrize(("spoken", "expected"), EXAMPLES)
def test_examples(spoken: str, expected: str) -> None:
    assert shown(spoken) == expected


def test_a_merged_word_keeps_the_timings_and_positions_of_what_it_replaces() -> None:
    merged = merge_numbers(timed("en mille neuf cent quarante-cinq la guerre"))

    assert [w.text for w in merged] == ["en", "1945", "la", "guerre"]
    number = merged[1]
    assert (number.start, number.end, number.source_indices) == (0.5, 2.4, (1, 2, 3, 4))
    assert [i for w in merged for i in w.source_indices] == list(range(7))


def test_words_apart_by_a_long_silence_are_not_merged() -> None:
    words = [WordTiming(text="vingt", start=0, end=0.4), WordTiming(text="mille", start=1.5, end=2)]
    assert [w.text for w in merge_numbers(words)] == ["20", "1000"]


def test_ordinary_sentences_are_left_alone() -> None:
    """Sentences written for this test (no real script is in the repository): nothing in them is a number to show."""
    text = (Path(__file__).parent / "fixtures" / "phrases_sans_nombre.txt").read_text(encoding="utf-8")
    for sentence in text.splitlines():
        assert shown(sentence) == sentence


def test_the_captions_show_digits_unless_switched_off() -> None:
    words = timed("En mille neuf cent quarante-cinq tout bascule.")
    scene = SceneTiming(index=0, text="", audio_path="", start=0, duration=5, words=words)
    timeline = Timeline(voice_engine="x", scenes=[scene])

    shown_timeline, sources = displayed(timeline, CaptionsConfig())
    assert [w.text for w in shown_timeline.words] == ["En", "1945", "tout", "bascule."]
    assert sources == [(0,), (1, 2, 3, 4), (5,), (6,)]
    assert displayed(timeline, CaptionsConfig(digits=False))[0].words == words
