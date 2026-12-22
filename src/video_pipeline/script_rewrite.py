"""The proposal of a rewrite asked by the person (#299, #360): ``rewrite.json``.

Nothing in the script changes by itself. Scenes that only make sense together (a connector, a name introduced
in one and used in the next) form a group, accepted at once.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from .effects import emphasis_problem, trigger_problem

REWRITE = "rewrite.json"
#: Longest instruction, like the angle of a video (``RunState.brief``).
MAX_INSTRUCTIONS = 1000
#: What makes an instruction about the first scene: only then may a chosen hook be rewritten.
_ABOUT_HOOK = re.compile(r"sc[èe]nes?\s*(n°\s*)?1\b|accroche|hook|premi[èe]re\s+(sc[èe]ne|phrase)", re.IGNORECASE)


class ProposedScene(BaseModel):
    """One scene Claude rewrites (the schema of its answer)."""

    index: int = Field(description="Index de la scène, à partir de 0 (la « scène 3 » d'une consigne est l'index 2).")
    text: str = Field(description="La nouvelle phrase dite par la voix.")
    claims: list[str] = Field(description="Les affirmations factuelles vérifiables de la nouvelle phrase.")
    emphasis: str | None = Field(description="Mot clé de la nouvelle phrase, recopié exactement, ou null.")
    trigger: str = Field(description="UN mot de la nouvelle phrase sur lequel l'action de l'image se produit.")
    depends_on: list[int] = Field(
        description="Index des autres scènes proposées sans lesquelles celle-ci ne se lit plus bien. Vide sinon."
    )
    reason: str = Field(description="Pour une scène retouchée seulement pour le raccord : pourquoi, en une phrase.")


class RewriteAnswer(BaseModel):
    scenes: list[ProposedScene] = Field(description="Uniquement les scènes dont le texte change.")


class SceneRewrite(BaseModel):
    #: Scene index, from 0.
    index: int
    before: str
    after: str
    claims: list[str] = Field(default_factory=list)
    emphasis: str | None = None
    trigger: str = ""
    depends_on: list[int] = Field(default_factory=list)
    reason: str = ""
    #: Scenes of the same group are accepted together.
    group: int = 0
    #: What accepting the group does to the paid voice (#302), filled by the run page; empty when nothing.
    voice_note: str = ""
    #: True when the voice can be kept: the person says the pronunciation does not change.
    voice_silent: bool = False


class Rewrite(BaseModel):
    scenes: list[SceneRewrite] = Field(default_factory=list)
    #: Why the whole proposal was refused (a rule it broke), in French.
    refused: str | None = None
    #: What the person asked for.
    instructions: str = ""
    #: Every scene text when the proposal was made: a neighbour changed since makes it out of date.
    texts: list[str] = Field(default_factory=list)

    @classmethod
    def load(cls, path: Path) -> Rewrite | None:
        try:
            return cls.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def group_of(self, index: int) -> list[SceneRewrite]:
        found = next((s for s in self.scenes if s.index == index), None)
        return [] if found is None else [s for s in self.scenes if s.group == found.group]

    def outdated(self, script: dict[str, Any], group: list[SceneRewrite]) -> bool:
        """True when a scene of ``group``, or one next to it, no longer reads as the proposal expected."""
        scenes = script.get("scenes") or []
        if any(s.index >= len(scenes) or scenes[s.index].get("text") != s.before for s in group):
            return True
        if not self.texts:
            return False  # a proposal made before #360
        if len(scenes) != len(self.texts):
            return True
        members = {s.index for s in group}
        near = {i + step for i in members for step in (-1, 1)} - members
        # A neighbour accepted from this very proposal is as expected.
        planned = {s.index: s.after for s in self.scenes}
        return any(0 <= i < len(scenes) and scenes[i].get("text") not in (self.texts[i], planned.get(i)) for i in near)


def _groups(scenes: list[SceneRewrite]) -> None:
    """Number the groups: scenes linked by ``depends_on``, in either direction."""
    root = {s.index: s.index for s in scenes}

    def find(index: int) -> int:
        while root[index] != index:
            index = root[index]
        return index

    for scene in scenes:
        for other in scene.depends_on:
            root[find(scene.index)] = find(other)
    for scene in scenes:
        scene.group = find(scene.index)


def build_proposal(
    raw: dict[str, Any], answer: RewriteAnswer, instructions: str, hook_locked: bool, hook_flagged: bool
) -> Rewrite:
    """The answer of Claude as a proposal: unknown scenes and unchanged texts left out, links cleaned.

    Args:
        hook_locked: a hook was chosen: scene 1 is only rewritten when asked for, never to join two sentences.
        hook_flagged: the reading asked to fix scene 1, which also counts as asking.
    """
    scenes = raw.get("scenes") or []
    texts = [str(scene.get("text", "")) for scene in scenes]
    found: dict[int, SceneRewrite] = {}
    for new in answer.scenes:
        if 0 <= new.index < len(texts) and new.text.strip() and new.text.strip() != texts[new.index].strip():
            found[new.index] = SceneRewrite(
                index=new.index,
                before=texts[new.index],
                after=new.text.strip(),
                claims=new.claims,
                emphasis=new.emphasis,
                trigger=new.trigger,
                depends_on=new.depends_on,
                reason=new.reason.strip(),
            )
    for scene in found.values():
        scene.depends_on = sorted({i for i in scene.depends_on if i in found and i != scene.index})
    rewrites = [found[i] for i in sorted(found)]
    _groups(rewrites)
    if hook_locked and not hook_flagged and not _ABOUT_HOOK.search(instructions):
        dropped = {s.group for s in rewrites if s.index == 0}
        rewrites = [s for s in rewrites if s.group not in dropped]
    return Rewrite(scenes=rewrites, instructions=instructions, texts=texts)


def _default_trigger(text: str, emphasis: str) -> str:
    """A word of ``text`` for the action to fall on: the key word, else the longest one after the first."""
    words = text.split()
    pool = emphasis.split()[:1] or words[1:] or words
    return max(pool, key=len).strip(".,;:!?…«»\"'()")


def apply_rewrite(raw: dict[str, Any], group: list[SceneRewrite]) -> dict[str, Any]:
    """A copy of ``raw`` with the scenes of ``group``: text, claims, key word and trigger. The shots stay."""
    script: dict[str, Any] = json.loads(json.dumps(raw))
    for new in group:
        scene = script["scenes"][new.index]
        scene["text"] = new.after
        scene["claims"] = list(new.claims)
        # Only a scene that had a key word keeps one: a rewrite adds none, nor brings back one that was removed (#376).
        had = scene.get("emphasis")
        words = (" ".join(str(word or "").split()) for word in ((new.emphasis, had) if had else ()))
        scene["emphasis"] = next((word for word in words if word and not emphasis_problem(new.after, word)), None)
        staging = scene.get("staging")
        if isinstance(staging, dict):
            candidates = (new.trigger, str(staging.get("trigger", "")))
            staging["trigger"] = next(
                (word for word in candidates if not trigger_problem(new.after, word)),
                _default_trigger(new.after, scene["emphasis"] or ""),
            )
    return script
