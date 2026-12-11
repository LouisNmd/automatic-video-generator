"""The publishing kit window: what to paste, where to post, what to remember, and what is already published."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from .. import run_state as rs
from ..publishing import PostContent
from ..publishing.cover import COVER, candidates, chosen_cover, default_cover
from ..publishing.kit import build_kits
from .run_detail import Media, RunDetail, media
from .runs import PublicationSummary


class KitTextView(BaseModel):
    id: str
    label: str
    text: str
    length: int
    limit: int | None = None


class ReminderView(BaseModel):
    id: str
    text: str


class PlatformKitView(BaseModel):
    platform: str
    label: str
    upload_url: str
    upload_hint: str
    texts: list[KitTextView] = Field(default_factory=list)
    reminders: list[ReminderView] = Field(default_factory=list)
    #: French warnings (a text over the limit of the platform): never a block.
    warnings: list[str] = Field(default_factory=list)
    published: PublicationSummary | None = None


class CoverCandidate(BaseModel):
    scene: int
    text: str
    image: Media | None = None


class CoverView(BaseModel):
    """The cover proposed with the video (ticket #118): a key frame, exported at 1080x1920 on request."""

    #: The scene that is the cover now (Louis's pick, else the default one); None without any key frame.
    scene: int | None = None
    default_scene: int | None = None
    candidates: list[CoverCandidate] = Field(default_factory=list)
    #: ``cover.png`` once exported (``PUT /api/runs/{run}/cover``).
    exported: Media | None = None


class PublishKit(BaseModel):
    run: str
    ready: bool
    #: Why the video cannot be published yet (not assembled…).
    blocker: str | None = None
    video: Media | None = None
    title: str = ""
    platforms: list[PlatformKitView] = Field(default_factory=list)
    cover: CoverView = Field(default_factory=CoverView)


def _cover(run_dir: Path, detail: RunDetail, script: dict[str, Any]) -> CoverView:
    from ..visuals import scene_image

    available = candidates(run_dir, script)
    texts = {s.index: s.text for s in detail.scenes or []}
    return CoverView(
        scene=chosen_cover(run_dir, script),
        default_scene=default_cover(run_dir, script),
        candidates=[
            CoverCandidate(scene=i, text=texts.get(i, ""), image=media(run_dir, scene_image(run_dir / "visuals", i)))
            for i in available
        ],
        exported=media(run_dir, run_dir / COVER),
    )


def preview(run_dir: Path, detail: RunDetail) -> PublishKit:
    state = rs.RunState.load(run_dir)
    assembled = state.steps["assemble"].status == "done" and detail.final is not None
    result = PublishKit(
        run=run_dir.name,
        ready=assembled,
        blocker=None if assembled else "La vidéo n'est pas encore assemblée.",
        video=detail.final,
        title=detail.title or "",
    )
    if assembled:
        content = PostContent.from_run(run_dir)
        for kit in build_kits(content):
            published = state.published.get(kit.platform)
            result.platforms.append(
                PlatformKitView(
                    platform=kit.platform,
                    label=kit.label,
                    upload_url=kit.upload_url,
                    upload_hint=kit.upload_hint,
                    texts=[KitTextView(**vars(t)) for t in kit.texts],
                    reminders=[ReminderView(**vars(r)) for r in kit.reminders],
                    warnings=kit.warnings,
                    published=PublicationSummary(**published.model_dump()) if published else None,
                )
            )
        result.cover = _cover(run_dir, detail, _raw_script(run_dir) or {})
    return result


def _raw_script(run_dir: Path) -> dict[str, Any] | None:
    import json

    try:
        data = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None
