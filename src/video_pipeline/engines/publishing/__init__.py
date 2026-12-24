"""Assisted publishing: the texts, the reminders and the marks of a video that Louis posts by hand.

There is no upload by API (YouTube locks videos sent by an unverified project to private, TikTok refuses apps for
personal use, Instagram needs a professional account): the app prepares everything, opens the platform's page and
Louis sends the video himself. Nothing here ever contacts a platform.
"""

from __future__ import annotations

from .base import PostContent
from .kit import PLATFORM_LABELS, PLATFORMS

__all__ = ["PLATFORMS", "PLATFORM_LABELS", "PostContent"]
