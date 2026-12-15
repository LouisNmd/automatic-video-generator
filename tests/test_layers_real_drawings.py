"""The layer checks and marks on Louis's real drawings (the ones of the 2D engine prototype), no network.

The drawings live in ``tests/fixtures/dessins_louis/`` as the original JPEG files. Each test states what the engine does
with them *today*; a drawing the engine refuses although it is a good one is an ``xfail(strict=True)``: the day the
engine accepts it, the test fails and the marker must go.
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("cv2")

from video_pipeline.layers import analysis, checks, marks
from video_pipeline.layers.marks import CONFIDENCE_THRESHOLD
from video_pipeline.layers.models import LayerKind

FIXTURES = Path(__file__).parent / "fixtures" / "dessins_louis"

# The JPEG files were never pushed (``*.jpg`` is in ``.gitignore``), so the CI cannot find them. Until they are added
# to the repository, the whole file is skipped rather than failing; it runs again by itself once the folder exists.
pytestmark = pytest.mark.skipif(
    not FIXTURES.is_dir(),
    reason="dessins réels de Louis absents de tests/fixtures/dessins_louis/ (jamais envoyés sur GitHub)",
)


def drawing(name: str) -> analysis.Image:
    return analysis.load_bgr(FIXTURES / f"{name}.jpg")


def codes(kind: LayerKind, name: str) -> list[tuple[str, bool]]:
    return [(r.code, r.soft) for r in checks.check_layer(kind, drawing(name))]


@pytest.mark.parametrize(
    ("kind", "name"),
    [
        ("walker", "marcheur_caisse"),
        ("walker", "marcheur_garcon"),
        ("walker", "marcheur_soldat"),
        ("walker", "marcheur_canne"),
        ("crowd", "foule_acclame"),
        ("crowd", "foule_dos"),
        ("face", "chat_yeux_ouverts"),
        ("face_closed", "chat_yeux_fermes"),
        ("hand_held", "main_enveloppe"),
        ("hand_open", "main_ouverte"),
        ("decor", "decor_montagnes"),
    ],
)
def test_the_real_drawings_are_accepted(kind: LayerKind, name: str) -> None:
    assert codes(kind, name) == []


def test_a_long_dress_is_a_soft_remark_not_a_failure() -> None:
    """The legs of the woman do not part: she becomes a paper cut-out, the drawing is kept."""
    assert codes("walker", "marcheuse_robe") == [("jambes", True)]
    rig = marks.walker_marks(checks.matte_of(drawing("marcheuse_robe")))
    assert set(rig.points) == {"ground"}


def test_the_pairs_differ_only_where_they_should() -> None:
    assert checks.check_pair("face_closed", drawing("chat_yeux_ouverts"), drawing("chat_yeux_fermes")) == []
    assert checks.check_pair("hand_open", drawing("main_enveloppe"), drawing("main_ouverte")) == []


@pytest.mark.parametrize("name", ["marcheur_caisse", "marcheur_garcon", "marcheur_soldat", "marcheur_canne"])
def test_the_walker_marks_are_found_without_any_click(name: str) -> None:
    rig = marks.walker_marks(checks.matte_of(drawing(name)))
    for key in ("ground", "crotch", "hip", "knee", "ankle"):
        mark = rig.points[key]
        assert 0 <= mark.x <= 1 and 0 <= mark.y <= 1
        assert mark.confidence >= CONFIDENCE_THRESHOLD, f"{name}: {key} would ask for a click"
        assert mark.source == "computed"
    assert rig.points["ground"].y > rig.points["ankle"].y > rig.points["knee"].y > rig.points["hip"].y
    assert rig.points["crotch"].y > rig.points["hip"].y


def test_the_cane_is_found_and_the_crate_is_carried_by_the_hands() -> None:
    cane = marks.walker_marks(checks.matte_of(drawing("marcheur_canne")))
    assert {"accessory_tip", "accessory_top"} <= set(cane.points)
    assert cane.points["accessory_tip"].y > 0.85, "the cane touches the ground"
    assert cane.points["accessory_top"].x < cane.points["hip"].x, "the hand holding it is in front of the body"


def test_the_cat_face_marks_the_eyes_and_the_ears() -> None:
    cat = marks.face_marks(drawing("chat_yeux_ouverts"), drawing("chat_yeux_fermes"), animal=True)
    assert cat.points["eye_left"].x < 0.5 < cat.points["eye_right"].x
    assert abs(cat.points["eye_left"].y - cat.points["eye_right"].y) < 0.03
    assert cat.points["ear_left"].y < cat.points["eye_left"].y
    for mark in cat.points.values():
        assert mark.confidence >= CONFIDENCE_THRESHOLD


@pytest.mark.xfail(
    strict=True,
    reason="Le sujet est coupé par le bas de l'image (plan américain) : refusé pour « bord ». À décider avec Louis.",
)
def test_the_subject_holding_the_cat_is_accepted() -> None:
    assert codes("standing", "sujet_chat") == []


@pytest.mark.xfail(
    strict=True,
    reason="Rue et clôture sont des décors à ciel vert (comme dans le prototype) : refusés comme « fond vert ».",
)
@pytest.mark.parametrize("name", ["decor_rue", "decor_cloture"])
def test_the_decors_with_a_green_sky_are_accepted(name: str) -> None:
    assert codes("decor", name) == []
