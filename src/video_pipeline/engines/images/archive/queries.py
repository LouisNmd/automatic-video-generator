"""Claude Haiku proposes what to type in the Commons search, from the scene (about 0,001 $)."""

from __future__ import annotations

from pydantic import BaseModel, Field

from ....connectors.claude import LLMClient
from ....core.config import Settings
from ....core.script_models import Script

SYSTEM = (
    "Tu proposes des recherches sur Wikimedia Commons pour trouver une photo ou une gravure d'époque qui montre ce "
    "que dit une scène d'une vidéo d'histoire. Des mots-clés courts et précis (lieu, personnage historique mort, "
    "objet, date), en anglais ou dans la langue du pays concerné. Jamais de personne vivante."
)


class Queries(BaseModel):
    queries: list[str] = Field(description="Trois recherches différentes, de 2 à 6 mots chacune.")


def propose(settings: Settings, script: Script, scene: int) -> list[str]:
    llm = LLMClient(settings)
    user = f"Histoire : {script.title}\nÉpoque et lieu : {script.setting}\nScène : {script.scenes[scene].text}"
    answer = llm.parse(SYSTEM, user, Queries, model=settings.archive.query_model)
    return [query.strip() for query in answer.queries if query.strip()][:3]
