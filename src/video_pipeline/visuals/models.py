"""Data kept about images: candidates found by the sources, and the image chosen for each scene."""

from __future__ import annotations

from pydantic import BaseModel, Field

#: How the image of a scene was obtained.
ARCHIVE = "archive"  # an archive image the judge found relevant
WEAK = "faible"  # best archive available, but judged below ``min_score``
REUSE = "reuse"  # another scene's image, cropped differently
AI = "ia"  # generated image (last resort)
MANUAL = "manuel"  # dropped in visuals/ by the user


class Candidate(BaseModel):
    """An image found by a source, not downloaded yet."""

    source: str
    source_id: str
    download_url: str
    page_url: str = ""
    #: Smaller version used to show the image to the judge and in the contact sheet.
    thumb_url: str = ""
    #: Size of the downloadable image, 0 when the source does not say.
    width: int = 0
    height: int = 0
    title: str = ""
    date: str = ""
    author: str = ""
    license: str = ""
    #: True when the licence requires crediting the author (CC BY, CC BY-SA…).
    attribution_required: bool = False

    @property
    def key(self) -> str:
        return f"{self.source}:{self.source_id}"

    @property
    def label(self) -> str:
        """Short description given to the judge."""
        parts = [self.source]
        if self.title:
            parts.append(self.title[:150])
        if self.date:
            parts.append(self.date[:40])
        return " — ".join(parts)


class ScoredCandidate(BaseModel):
    candidate: Candidate
    #: Relevance out of 10 given by the judge (None when the judge is off).
    score: int | None = None
    reason: str = ""
    #: Thumbnail, relative to the visuals folder.
    thumb: str = ""


class VisualEntry(BaseModel):
    """The image of one scene (``visuals/index.json``)."""

    #: Visual plan the image was found for: a different plan means a new search.
    query: str
    file: str
    kind: str = ARCHIVE
    source: str = ""
    source_id: str | None = None
    source_url: str | None = None
    title: str = ""
    date: str = ""
    author: str = ""
    license: str = ""
    attribution_required: bool = False
    sha256: str | None = None
    score: int | None = None
    reason: str = ""
    #: Scene whose image was reused (``kind == "reuse"``).
    reused_from: int | None = None
    #: Images already shown for this scene and rejected with ``regenerate``.
    rejected: list[str] = Field(default_factory=list)
    #: Every image considered, best first (contact sheet and ``pick``).
    candidates: list[ScoredCandidate] = Field(default_factory=list)

    @property
    def key(self) -> str | None:
        """Identity of the archive image, used so that no image appears twice."""
        if self.kind in (REUSE, AI, MANUAL) or not self.source_id:
            return None
        return f"{self.source}:{self.source_id}"
