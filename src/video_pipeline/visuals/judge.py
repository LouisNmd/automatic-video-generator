"""Claude looks at the candidate images and scores how well each one matches the voice-over."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

from loguru import logger
from pydantic import BaseModel, Field

from ..config import Settings
from ..llm import LLMClient
from ..script_models import VisualPlan

SYSTEM = """Tu es documentaliste pour des vidéos courtes d'histoire (TikTok, Reels, Shorts).
Pour une phrase de la voix-off, tu reçois des images d'archive numérotées. Note chacune de 0 à 10 selon
qu'elle montre ce que la voix dit à ce moment-là :
- 9-10 : exactement la personne, le lieu, le document ou l'événement dont on parle, à la bonne époque ;
- 7-8 : le bon sujet, mais un autre moment ou un autre angle (autre photo de la même personne, le même lieu) ;
- 5-6 : lié de près (la bonne époque et le bon contexte, sans le sujet exact) ;
- 2-4 : vaguement lié ; 0-1 : hors sujet.
Mets 0 à 2 quelle que soit la pertinence du titre si l'image montre une autre personne que celle nommée, est
anachronique (photo moderne pour une scène ancienne), est une page de texte illisible, un plan, un schéma
technique, un logo, une signature ou une reproduction trop petite ou trop abîmée pour un écran de téléphone.
Fie-toi à ce que tu vois ; le titre et la date de la source servent seulement à identifier ce qui est montré.
Pour chaque image, donne une raison très courte en français (10 mots maximum)."""


class ImageScore(BaseModel):
    image: int = Field(description="Numéro de l'image.")
    score: int = Field(description="Note de 0 à 10.")
    reason: str = Field(description="Raison très courte, en français.")


class Judgement(BaseModel):
    scores: list[ImageScore]


class VisualJudge:
    MAX_IMAGES = 12

    def __init__(self, settings: Settings, llm: LLMClient | None = None) -> None:
        self.settings = settings
        self.llm = llm or LLMClient(settings)

    def score(
        self,
        text: str,
        plan: VisualPlan,
        images: list[tuple[str, Path]],
        context: tuple[str, str] = ("", ""),
    ) -> list[tuple[int, str]]:
        """Return (score, reason) for each image, in the order given.

        Args:
            text: what the voice says during the scene.
            plan: the scene's visual plan.
            images: (label, thumbnail) pairs; at most ``MAX_IMAGES`` are judged, the others get 0.
            context: text of the previous and next scenes.
        """
        judged = images[: self.MAX_IMAGES]
        if not judged:
            return []
        previous, following = context
        intro = [
            f"Voix-off pendant l'image : « {text} »",
            f"Phrase précédente : « {previous} »" if previous else "",
            f"Phrase suivante : « {following} »" if following else "",
            f"Image idéale : {plan.description}",
            f"Sujets : {', '.join(plan.entities)}" if plan.entities else "",
            f"Époque : {plan.era}" if plan.era else "",
        ]
        content: list[dict[str, Any]] = [{"type": "text", "text": "\n".join(line for line in intro if line)}]
        for n, (label, thumb) in enumerate(judged, 1):
            content.append({"type": "text", "text": f"Image {n} — {label}"})
            content.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": "image/jpeg",
                        "data": base64.b64encode(thumb.read_bytes()).decode("ascii"),
                    },
                }
            )
        content.append({"type": "text", "text": f"Note les {len(judged)} images."})
        result = self.llm.parse(SYSTEM, content, Judgement, model=self.settings.visuals.judge_model, max_tokens=4000)
        by_number = {s.image: (max(0, min(10, s.score)), s.reason.strip()) for s in result.scores}
        missing = [n for n in range(1, len(judged) + 1) if n not in by_number]
        if missing:
            logger.warning(f"Juge : images non notées {missing}")
        return [by_number.get(n, (0, "non notée")) for n in range(1, len(images) + 1)]
