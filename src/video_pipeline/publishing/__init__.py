"""Publishing to YouTube Shorts, TikTok and Instagram Reels."""

from __future__ import annotations

from typing import Any, Protocol

from ..config import Settings
from .base import PostContent
from .instagram import InstagramPublisher
from .tiktok import TikTokPublisher
from .youtube import YouTubePublisher

PLATFORMS = ("youtube", "tiktok", "instagram")


class Publisher(Protocol):
    name: str

    def publish(self, content: PostContent) -> dict[str, str]: ...


def get_publisher(name: str, settings: Settings) -> Any:
    publishers = {"youtube": YouTubePublisher, "tiktok": TikTokPublisher, "instagram": InstagramPublisher}
    return publishers[name](settings)


__all__ = ["PLATFORMS", "PostContent", "Publisher", "get_publisher"]
