"""Hashtags are published in lower case (#308)."""

from __future__ import annotations

from pathlib import Path

from video_pipeline.engines.publishing.base import PostContent, normalize_hashtags
from video_pipeline.engines.publishing.kit import build_kit


def test_hashtags_are_lower_case_clean_and_unique() -> None:
    tags = ["#Histoire", "histoire", "Été", "l'histoire", "faits-divers", "1789", "Roi 👑", "  ", "#"]
    assert normalize_hashtags(tags) == ["histoire", "été", "lhistoire", "faitsdivers", "1789", "roi"]


def test_the_caption_and_the_youtube_kit_have_no_capital() -> None:
    content = PostContent(Path("final.mp4"), "T", "D", ["Histoire", "Shorts"])
    assert "#histoire #shorts" in content.caption
    kit = build_kit(content, "youtube")
    text = str(kit)
    assert "#shorts" in text and "#Shorts" not in text and "#Histoire" not in text
    assert text.count("#shorts #shorts") == 0
