"""« Dessins à vérifier » only lists the drawings a scene uses today (#297)."""

from __future__ import annotations

import json
from pathlib import Path

from video_pipeline.app.layers_review import layers_review
from video_pipeline.core import run_state as rs
from video_pipeline.core.config import Settings
from video_pipeline.core.scene2d_choices import Choices, SceneChoice, save_choices
from video_pipeline.engines.images.layers.generator import LayerGenerator

from .test_engine2d_api import _drawn_run


def test_another_mode_hides_the_drawings_and_coming_back_lists_them_again(tmp_path: Path) -> None:
    run = _drawn_run(tmp_path, draw=False)
    visuals = run / rs.VISUALS_DIR
    settings = Settings()
    raw = json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))
    specs, _, _ = LayerGenerator(settings).specs(raw, None, visuals)
    spec = specs[0]
    index = LayerGenerator.load_index(visuals)
    from video_pipeline.engines.images.layers.models import LayerEntry

    (visuals / "layers").mkdir(parents=True, exist_ok=True)
    (visuals / "layers" / "refused.png").write_bytes(b"x")
    index.layers[spec.id] = LayerEntry(key="k", kind=spec.kind, file="refused.png", refused=True, refusals=["coupé"])
    LayerGenerator.save_index(visuals, index)

    listed = layers_review(run, settings)
    assert [item.id for item in listed] == [spec.id]
    assert listed[0].scenes == [i + 1 for i in sorted(spec.scenes)]

    save_choices(visuals, Choices(scenes={str(i): SceneChoice(mode="still") for i in spec.scenes}))
    assert layers_review(run, settings) == []
    save_choices(visuals, Choices())
    assert [item.id for item in layers_review(run, settings)] == [spec.id]

    (run / rs.SCRIPT).write_text("{", encoding="utf-8")
    assert layers_review(run, settings) == []
