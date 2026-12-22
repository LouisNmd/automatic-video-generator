"""The narrator's pen (#359): what Claude is asked, and the blind comparison Louis reads."""

from __future__ import annotations

import importlib.util
import random
import sys
from pathlib import Path

from video_pipeline.script_generator import ScriptGenerator

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("eval_scripts", ROOT / "scripts" / "eval_scripts.py")
assert spec and spec.loader
evaluation = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = evaluation  # dataclasses look their module up
spec.loader.exec_module(evaluation)


def test_the_prompt_asks_for_a_story_and_no_longer_encourages_labels() -> None:
    sent = ScriptGenerator._load_system_prompt()
    assert sent.index("Plume (la voix du narrateur)") < sent.index("Rythme :")
    before, _, rest = sent.partition("Plume (la voix du narrateur)")
    outside = before + rest[rest.index("Rythme :") :]
    assert not any(label in outside for label in ("Problème :", "Résultat :", "tout bascule"))
    assert "exactitude, clarté, plume, rythme" in sent
    assert "Cavendish" not in sent and "Anticythère" not in sent  # test subjects


def _draft(text: str) -> object:
    return evaluation.Draft([text], ["un fait"], 2, [], [], ["douteux : un fait"], 0.1)


def test_the_report_hides_which_version_is_which_until_the_end() -> None:
    results = [("Sujet", _draft("Texte ancien"), _draft("Texte nouveau"))]
    seen = set()
    for seed in range(20):
        report = evaluation.blind_report(results, random.Random(seed))
        body, _, answer = report.partition("## Réponse")
        assert "ancien =" not in body and "A = " not in body and "| 0 |" in body
        old_is_a = body.index("Texte ancien") < body.index("Texte nouveau")
        assert ("A = ancien" in answer) is old_is_a
        seen.add(old_is_a)
    assert seen == {True, False}
    assert "Essais : 2" in report and "Coût total : 0.20 $" in report
