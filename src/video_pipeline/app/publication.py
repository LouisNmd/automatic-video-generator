"""The publishing kit window: what to paste, where to post, what to remember, and what is already published."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from ..core import cover_data
from ..core import run_state as rs
from ..core.local_models import models_available
from ..core.scene_picture import shown_image
from ..engines.publishing import PostContent, cover
from ..engines.publishing import sources as publishing_sources
from ..engines.publishing.cover import COVER, candidates, chosen_cover, default_cover
from ..engines.publishing.kit import build_kits
from ..engines.titles.title_engine import read_titles
from .run_detail import media
from .run_views import Media, RunDetail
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
    sources: int = 0
    published: PublicationSummary | None = None


class CoverCandidate(BaseModel):
    scene: int
    text: str
    image: Media | None = None


class CoverView(BaseModel):
    """The thumbnail of the video (#118, #424): its scene, its choices and whether ``cover.png`` follows them."""

    #: The scene that is the cover now (Louis's pick, else the default one); None without any key frame.
    scene: int | None = None
    default_scene: int | None = None
    candidates: list[CoverCandidate] = Field(default_factory=list)
    #: ``cover.png`` once made (``PUT /api/runs/{run}/cover``).
    exported: Media | None = None
    #: ``cover.png`` follows the drawing and the choices below.
    up_to_date: bool = False
    #: Chosen style (None = automatic) and the one of the made background.
    style: Literal["A", "B", "C"] | None = None
    used_style: Literal["A", "B", "C"] | None = None
    #: Typed text (None = the one of the titles) and the one proposed by « Titre ».
    text: str | None = None
    proposed_text: str = ""
    #: Index of the yellow line; None = the last one, -1 = none.
    strong_line: int | None = None
    #: The lines of the title as they are laid out, for the choice of the yellow one.
    lines: list[str] = Field(default_factory=list)
    outline: bool = True
    #: Why there is no outline or no close-up.
    note: str = ""
    warning: str = ""
    #: The parallax tools are downloaded (needed for the white outline).
    models_ready: bool = False


class PublishKit(BaseModel):
    run: str
    ready: bool
    #: Why the video cannot be published yet (not assembled…).
    blocker: str | None = None
    video: Media | None = None
    title: str = ""
    platforms: list[PlatformKitView] = Field(default_factory=list)
    cover: CoverView = Field(default_factory=CoverView)
    #: The box « Ajouter les sources » (#503), and why there is nothing to add.
    sources_wanted: bool = True
    sources_note: str = ""


def _cover(run_dir: Path, detail: RunDetail, script: dict[str, Any]) -> CoverView:

    available = candidates(run_dir, script)
    texts = {s.index: s.text for s in detail.scenes or []}
    choices = cover.read_choices(run_dir)
    text = cover.text_of(run_dir, choices)
    used, note = None, ""
    try:
        background = cover_data.read_background(run_dir, cover.background_key(run_dir, script, choices))
    except ValueError:
        background = None
    if background is not None:
        used, note = background.style, background.note
    words = len(cover.clean_title(text).split())
    return CoverView(
        scene=chosen_cover(run_dir, script),
        default_scene=default_cover(run_dir, script),
        candidates=[
            CoverCandidate(scene=i, text=texts.get(i, ""), image=media(run_dir, shown_image(run_dir / "visuals", i)))
            for i in available
        ],
        exported=media(run_dir, run_dir / COVER),
        up_to_date=cover.up_to_date(run_dir, script, choices),
        style=choices.style,
        used_style=used,
        text=choices.text,
        proposed_text=read_titles(run_dir).chosen.thumbnail or "",
        strong_line=choices.strong_line,
        lines=cover.title_lines(text),
        outline=choices.outline,
        note=note,
        warning=f"{words} mots : {cover.ADVISED_WORDS} au plus sont conseillés." if words > cover.ADVISED_WORDS else "",
        models_ready=models_available(),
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
        found, why = publishing_sources.find(run_dir)
        result.sources_wanted = publishing_sources.wanted(run_dir)
        result.sources_note = why if result.sources_wanted else ""
        # A video already marked as published keeps the texts it was posted with.
        without = tuple(p for p, mark in state.published.items() if not mark.sources)
        for kit in build_kits(content, found if result.sources_wanted else [], without):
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
                    sources=kit.sources,
                    published=PublicationSummary(**published.model_dump()) if published else None,
                )
            )
        result.cover = _cover(run_dir, detail, _raw_script(run_dir) or {})
    return result


def _raw_script(run_dir: Path) -> dict[str, Any] | None:

    try:
        data = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None
