"""Redrawing one drawing pays for that drawing only, in every plan type kept (#294)."""

from __future__ import annotations

from pathlib import Path

import pytest

from video_pipeline.core.hashing import sha256_file
from video_pipeline.engines.images.layers.generator import LAYERS_DIR

from .test_layers import make, make_script, run  # noqa: F401  (fixture)

pytestmark = pytest.mark.slow


def test_one_drawing_asked_is_one_call_and_leaves_the_others(run: tuple[Path, Path]) -> None:  # noqa: F811
    _, visuals = run
    gen, _ = make()
    gen.generate(make_script(), visuals)
    specs, _, _ = gen.specs(make_script())
    for spec in specs:
        others = {s.file: sha256_file(visuals / LAYERS_DIR / s.file) for s in specs if s.id != spec.id}
        again, ai = make()
        plan = again.plan(make_script(), visuals, redraw={spec.id})
        assert plan.new == [spec.id]  # the cost announced is that drawing only
        again.generate(make_script(), visuals, redraw={spec.id})
        assert len(ai.calls) == 1, spec.id
        assert {name: sha256_file(visuals / LAYERS_DIR / name) for name in others} == others


def test_a_refused_drawing_and_a_complete_run_are_never_drawn_again_by_themselves(
    run: tuple[Path, Path],  # noqa: F811
) -> None:
    _, visuals = run
    gen, _ = make(bad={"scene": 1})
    report = gen.generate(make_script(), visuals)
    assert report.refused or report.flagged
    again, ai = make()
    assert again.plan(make_script(), visuals).new == []
    again.generate(make_script(), visuals)
    assert ai.calls == []
