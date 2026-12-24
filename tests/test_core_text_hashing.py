"""The shared text comparisons and hashes of ``core`` (#446): a change here changes keys and refusals."""

from __future__ import annotations

from pathlib import Path

from video_pipeline.core import hashing
from video_pipeline.core.text import normalize, plain, slugify


def test_accents_case_and_curly_apostrophes_are_ignored() -> None:
    assert plain("L’Été, À Côté !") == "l'ete, a cote !"
    assert normalize("« Soudain, »") == "soudain"
    assert normalize("L’Été") == "lete"
    assert slugify("Le chat élu maire : d'une ville !") == "le-chat-elu-maire-dune-ville"


# The expected values were computed with the expressions used before the move.
def test_the_recipes_give_the_same_bytes_as_before(tmp_path: Path) -> None:
    empty = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    path = tmp_path / "f"
    path.write_bytes(b"")
    assert hashing.sha256_file(path) == hashing.sha256_text("") == hashing.sha256_bytes(b"") == empty
    data = {"b": "é", "a": Path("x")}
    plain_json = hashing.sha256_json(data, ensure_ascii=False, sort_keys=False, default=str)
    assert plain_json == hashing.sha256_text('{"b": "é", "a": "x"}')
    assert hashing.sha256_json(data, ensure_ascii=True, sort_keys=True, default=str) == hashing.sha256_text(
        '{"a": "x", "b": "\\u00e9"}'
    )
