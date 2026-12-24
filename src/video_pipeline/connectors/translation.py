"""French ⇄ English by the small model, for every text the person writes in French and a service reads in English.

One call for all the texts of a save. Nothing is kept here: the caller saves only when every text came back.
"""

from __future__ import annotations

import re

from pydantic import BaseModel

from ..core.config import Settings
from .claude import LLMClient

_SYSTEM = (
    "You translate texts that describe a picture, a scene or a piece of music, between English and French. Keep every "
    "detail, add none, keep the proper names and the numbers written in digits. A text already written in the "
    "requested language comes back unchanged. Answer with the same field identifiers."
)

#: A number typed in digits, thousands and decimals included.
_NUMBER = re.compile(r"\d+(?:[ \u00a0\u202f.,]\d+)*")


class _Text(BaseModel):
    id: str
    text: str


class _Texts(BaseModel):
    fields: list[_Text]


def translate(llm: LLMClient, settings: Settings, language: str, texts: dict[str, str]) -> dict[str, str]:
    """``texts`` (identifier → text) in ``language`` (« English », « French »); an empty answer is left out."""
    user = f"Translate into {language}:\n" + "\n".join(f"[{name}] {text}" for name, text in texts.items())
    model = settings.assembler.ambience.translate_model
    answer = llm.parse(_SYSTEM, user, _Texts, model=model, max_tokens=2000)
    return {item.id: item.text.strip() for item in answer.fields if item.text.strip()}


def _numbers(text: str) -> list[int]:
    return [int(re.sub(r"\D", "", found)) for found in _NUMBER.findall(text)]


def _lost(french: str, english: str) -> list[int]:
    """Numbers typed in French and absent from the English.

    Small ones may be written in words, and « années 60 » becomes « 1960s »: neither counts as lost.
    """
    said = _numbers(english)
    decades = {m % 100 for m in said}
    return [n for n in _numbers(french) if n > 12 and n not in said and not (n < 100 and n in decades)]


def to_english(llm: LLMClient, settings: Settings, french: dict[str, str]) -> dict[str, str]:
    """Every text in English, or nothing.

    Raises:
        RuntimeError: with a French message: the call failed, a text is missing, or a number was lost twice.
    """
    problem = ""
    for _ in range(2):
        try:
            found = translate(llm, settings, "English", french)
        except Exception as e:
            raise RuntimeError(f"Traduction impossible ({e}). Rien n'a été enregistré : réessayez.") from e
        if any(name not in found for name in french):
            problem = "réponse incomplète"
            continue
        lost = sorted({n for name, text in french.items() for n in _lost(text, found[name])})
        if not lost:
            return {name: found[name] for name in french}
        problem = f"nombre absent de l'anglais : {', '.join(map(str, lost))}"
    raise RuntimeError(f"Traduction refusée ({problem}). Rien n'a été enregistré : réessayez.")
