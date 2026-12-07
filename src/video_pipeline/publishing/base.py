"""What gets published, and how the caption is built."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .. import run_state as rs
from ..utils import probe_duration


@dataclass
class PostContent:
    """Everything a platform needs to publish one video."""

    video_path: Path
    title: str
    description: str
    hashtags: list[str]
    credits: list[str] = field(default_factory=list)
    duration: float = 0.0
    #: Some images were generated: said in the caption, as the platforms ask for realistic synthetic content.
    ai_images: bool = False

    @property
    def caption(self) -> str:
        """Description, hashtags, then image credits (required for CC BY / CC BY-SA images)."""
        parts = [self.description.strip()]
        if self.hashtags:
            parts.append(" ".join(f"#{tag.lstrip('#').replace(' ', '')}" for tag in self.hashtags))
        if self.ai_images:
            parts.append("Certaines illustrations sont générées par IA.")
        if self.credits:
            parts.append("Images : " + " ; ".join(self.credits))
        return "\n\n".join(part for part in parts if part)

    @classmethod
    def from_run(cls, run_dir: Path) -> PostContent:
        video = run_dir / rs.FINAL
        if not video.exists():
            raise FileNotFoundError(f"{video} introuvable : lancez d'abord video-gen assemble {run_dir}")
        script = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))
        credits_path = run_dir / "credits.txt"
        credits = []
        ai_images = False
        if credits_path.exists():
            # "Scène 3 : Author, CC BY-SA 4.0 — url" → "Author, CC BY-SA 4.0 — url" (CC BY only).
            for line in credits_path.read_text(encoding="utf-8").splitlines():
                text = line.split(" : ", 1)[-1]
                ai_images = ai_images or "générée par IA" in text
                if "CC BY" in text and text not in credits:
                    credits.append(text)
        return cls(
            video_path=video,
            title=script.get("title", "").strip(),
            description=script.get("description", "").strip(),
            hashtags=list(script.get("hashtags", [])),
            credits=credits,
            duration=probe_duration(video),
            ai_images=ai_images,
        )
