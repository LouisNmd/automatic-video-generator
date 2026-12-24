"""Spelling proposals (#303): the guards drop anything that is not a plain correction; nothing is applied."""

import pytest

from video_pipeline.core.config import Settings
from video_pipeline.engines.script.proofreader import Fix, Proofreader, Proofreading, ProofreadingRecord, refusal

SCRIPT = {
    "scenes": [
        {"text": "En 1518, il son parti voir Napoléon à Paris.", "emphasis": "Napoléon"},
    ]
}


def _fix(before: str, after: str) -> Fix:
    return Fix(scene=0, before=before, after=after, kind="grammaire", reason="accord")


def test_a_plain_correction_is_offered():
    assert refusal(SCRIPT, _fix("il son parti", "ils sont partis")) is None


@pytest.mark.parametrize(
    "before, after",
    [
        ("1518", "1519"),
        ("voir Napoléon", "voir Bonaparte"),
        ("il son parti", "il est finalement allé très loin"),
        ("introuvable", "trouvable"),
    ],
)
def test_anything_else_is_dropped(before, after):
    assert refusal(SCRIPT, _fix(before, after))


def test_the_record_keeps_only_what_passes(tmp_path):
    class Llm:
        def parse(self, system, user, schema, *, model):
            assert model == "claude-haiku-5-5"
            return Proofreading(fixes=[_fix("il son parti", "ils sont partis"), _fix("1518", "1519")])

    record = Proofreader(Llm(), Settings()).check(SCRIPT, tmp_path)  # type: ignore[arg-type]
    assert [f.after for f in record.fixes] == ["ils sont partis"]
    assert ProofreadingRecord.load(tmp_path / "proofreading.json") == record
