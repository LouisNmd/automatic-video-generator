"""The publish window: what will be posted, where, and what to know before confirming."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, Field

from .. import run_state as rs
from ..config import Settings
from ..publishing import PLATFORMS
from .accounts import Account
from .run_detail import Media, RunDetail


class PlatformState(BaseModel):
    platform: str
    label: str
    #: Checked by default (``publish.platforms``).
    default: bool
    ready: bool
    published_url: str | None = None
    published_at: str | None = None
    warnings: list[str] = Field(default_factory=list)


class PublishPreview(BaseModel):
    run: str
    ready: bool
    #: Why the video cannot be published yet (not assembled…).
    blocker: str | None = None
    video: Media | None = None
    title: str = ""
    caption: str = ""
    description: str = ""
    hashtags: list[str] = Field(default_factory=list)
    platforms: list[PlatformState] = Field(default_factory=list)


def preview(run_dir: Path, detail: RunDetail, settings: Settings, accounts: list[Account]) -> PublishPreview:
    state = rs.RunState.load(run_dir)
    assembled = state.steps["assemble"].status == "done" and detail.final is not None
    result = PublishPreview(
        run=run_dir.name,
        ready=assembled,
        blocker=None if assembled else "La vidéo n'est pas encore assemblée.",
        video=detail.final,
        title=detail.title or "",
        caption=detail.caption or "",
        description=detail.description or "",
        hashtags=detail.hashtags,
    )
    by_platform = {account.platform: account for account in accounts}
    for platform in PLATFORMS:
        account = by_platform.get(platform)
        warnings: list[str] = []
        if platform == "youtube" and settings.publish.youtube.privacy == "private":
            warnings.append(
                "Envoyée en privé : sans audit de votre projet API YouTube, la vidéo reste verrouillée en privé."
            )
        if platform == "tiktok":
            warnings.append("Envoyée dans vos brouillons TikTok : terminez la publication dans l'app TikTok.")
        if account is not None and account.warning:
            warnings.append(account.warning)
        if account is not None and not account.connected:
            warnings.append(f"Compte non connecté : {account.detail}.")
        published = state.published.get(platform)
        result.platforms.append(
            PlatformState(
                platform=platform,
                label=account.label if account else platform,
                default=platform in settings.publish.platforms,
                ready=bool(account and account.connected),
                published_url=(published.url or published.status) if published else None,
                published_at=published.at if published else None,
                warnings=warnings,
            )
        )
    return result
