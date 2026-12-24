from __future__ import annotations

import json
from pathlib import Path

from video_pipeline.core import run_state as rs
from video_pipeline.engines.publishing import PostContent

from .conftest import make_tone, requires_ffmpeg


def _content(tmp_path: Path, size: int = 1000) -> PostContent:
    video = tmp_path / "final.mp4"
    video.write_bytes(b"\0" * size)
    return PostContent(
        video_path=video,
        title="Le roi qui a renoncé au trône",
        description="Il a tout lâché.",
        hashtags=["histoire", "#royauté", "fait insolite"],
        credits=["Jean Dupont, CC BY-SA 4.0 — https://commons/1"],
        duration=50.0,
    )


def test_caption_has_hashtags_and_credits(tmp_path: Path) -> None:
    caption = _content(tmp_path).caption
    assert caption == (
        "Il a tout lâché.\n\n#histoire #royauté #faitinsolite\n\nImages : Jean Dupont, CC BY-SA 4.0 — https://commons/1"
    )


@requires_ffmpeg
def test_content_from_run_keeps_only_attribution_credits(tmp_path: Path) -> None:
    script = {"title": "T", "description": "D", "hashtags": ["h"], "scenes": []}
    (tmp_path / rs.SCRIPT).write_text(json.dumps(script), encoding="utf-8")
    (tmp_path / "credits.txt").write_text(
        "Scène 0 : A, CC BY 4.0 — u1\nScène 1 : B, Pixabay Content License — u2\nScène 2 : C, Public domain — u3\n",
        encoding="utf-8",
    )
    make_tone(tmp_path / rs.FINAL, 1.0)
    content = PostContent.from_run(tmp_path)
    assert content.credits == ["A, CC BY 4.0 — u1"]
