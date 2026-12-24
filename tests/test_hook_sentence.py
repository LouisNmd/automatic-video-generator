"""The hook shown keeps its closing mark and what follows it (#312)."""

from __future__ import annotations

import pytest

from video_pipeline.core.script_models import first_sentence, hook_sentence


@pytest.mark.parametrize(
    ("text", "sentence", "rest"),
    [
        (
            "Saurez-vous trouver l'âge de celui qui repose ici ? La réponse est gravée en fractions.",
            "Saurez-vous trouver l'âge de celui qui repose ici ?",
            "La réponse est gravée en fractions.",
        ),
        ("Un roi sans couronne", "Un roi sans couronne", ""),
        ("Il attend… Personne ne vient.", "Il attend…", "Personne ne vient."),
        ("Il a payé 1.500 euros. Comptant.", "Il a payé 1.500 euros.", "Comptant."),
        ("M. Dupont est mort. Deux fois.", "M. Dupont est mort.", "Deux fois."),
    ],
)
def test_the_first_sentence_keeps_its_mark_and_the_rest(text: str, sentence: str, rest: str) -> None:
    parts = hook_sentence(text)
    assert (parts.sentence, parts.rest) == (sentence, rest)


def test_the_word_rules_are_unchanged() -> None:
    assert first_sentence("M. Dupont est mort.") == "M"
