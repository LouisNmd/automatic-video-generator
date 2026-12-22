"""Attention relances and key words of a script written by Claude (ticket #83).

A *relance* is a short connector that re-hooks the viewer (« Et là, tout bascule. », « Sauf que… »). They are
spoken, so they are found by their opening words, never by a model. The rules here only flag what a script written
by Claude must fix; a script edited by hand is never blocked by them (``validate_script(require_motion=False)``).
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from .effects import emphasis_problem, normalize

if TYPE_CHECKING:
    from .script_models import Script

#: Openings of a sentence that re-hook the viewer, normalised (no case, accent or punctuation). Longest first so
#: « et pourtant » is not read as « et ». Extend this list rather than the prompt when a good connector is missing.
CONNECTORS: tuple[str, ...] = (
    "et la",
    "et pourtant",
    "mais voila",
    "sauf que",
    "du coup",
    "probleme",
    "resultat",
    "pourtant",
    "soudain",
    "alors",
    "mais",
    "or",
)

#: When there are too many key words, those of these beats are kept first.
KEY_WORD_PRIORITY = ("turn", "payoff", "hook")


#: Beats on which the strongest image (``crash_zoom``) may be used: the hook and the turn.
PEAK_BEATS = ("hook", "turn")
#: The payoff is the last scene or two (3 to 5 seconds): longer, the ending drags and its last line loses its force.
PAYOFF_MAX_SCENES = 2

#: Promises of a sequel or of a second part (normalised words). A video that announces a sequel it does not deliver
#: wastes the viewer's trust (ticket #100); the hook keeps its single question, only the payoff answers it.
SEQUEL_PHRASES: tuple[str, ...] = (
    "partie 2",
    "partie deux",
    "partie ii",
    "part 2",
    "episode 2",
    "episode suivant",
    "episode prochain",
    "prochain episode",
    "suite au prochain",
    "suite dans la prochaine",
    "a suivre",
    "abonnetoi pour la suite",
    "abonnezvous pour la suite",
    "abonne toi pour la suite",
    "abonnez vous pour la suite",
    "dans la prochaine video",
    "dans une prochaine video",
)

_SENTENCE_START = re.compile(r"(?:^|(?<=[.!?…])\s+)")


def sentence_openings(text: str) -> list[list[str]]:
    """The normalised words of each sentence of ``text`` (punctuation and accents dropped)."""
    sentences = [part for part in _SENTENCE_START.split(text.strip()) if part.strip()]
    return [[normalize(word) for word in sentence.split() if normalize(word)] for sentence in sentences]


def connectors_in(text: str) -> list[str]:
    """The connectors that open a sentence of ``text``, in order (the entries of :data:`CONNECTORS`)."""
    found: list[str] = []
    for words in sentence_openings(text):
        for connector in CONNECTORS:
            size = len(connector.split())
            if words[:size] == connector.split():
                found.append(connector)
                break
    return found


def rhythm_problems(script: Script, max_key_words: int = 3) -> list[str]:
    """The rhythm problems of a script just written by Claude (French messages, empty when it is fine)."""
    problems: list[str] = []
    seen: dict[str, int] = {}
    relances_in_story = 0
    for index, scene in enumerate(script.scenes):
        found = connectors_in(scene.text)
        if scene.beat in ("stakes", "turn"):
            relances_in_story += len(found)
        for connector in dict.fromkeys(found):
            if connector in seen:
                problems.append(
                    f"scène {index} : le mot de relance « {connector} » est déjà utilisé en scène {seen[connector]} "
                    "(varie les mots de liaison)"
                )
            else:
                seen[connector] = index
    if script.scenes and relances_in_story == 0:
        problems.append(
            "aucune relance d'attention dans les scènes stakes et turn : ajoute un mot de liaison "
            "(« Et là… », « Sauf que… », « Alors… ») toutes les 3 ou 4 scènes"
        )
    problems += emphasis_problems(script, max_key_words)
    problems += peak_end_problems(script)
    problems += sequel_problems(script)
    return problems


def sequel_problems(script: Script) -> list[str]:
    """No « partie 2 » nor « suite au prochain épisode » in what is spoken, nor in the title or the description."""
    problems: list[str] = []
    places = [(f"scène {i}", scene.text) for i, scene in enumerate(script.scenes)]
    places += [("le titre", script.title), ("la description", script.description)]
    for place, text in places:
        words = " ".join(normalize(word) for word in text.split() if normalize(word))
        found = next((phrase for phrase in SEQUEL_PHRASES if f" {phrase} " in f" {words} "), None)
        if found:
            problems.append(
                f"{place} : annonce une suite (« {found} »). Une vidéo se suffit à elle-même : "
                "supprime l'annonce, la chute répond à l'accroche"
            )
    return problems


def emphasis_problems(script: Script, max_key_words: int = 3) -> list[str]:
    """A key word must be written in its scene, at most 3 words, and only a few scenes of the video have one."""
    problems: list[str] = []
    chosen = 0
    for index, scene in enumerate(script.scenes):
        if not (scene.emphasis or "").strip():
            continue
        chosen += 1
        problem = emphasis_problem(scene.text, scene.emphasis or "")
        if problem:
            problems.append(f"scène {index} : {problem}")
    if chosen > max_key_words:
        problems.append(f"{chosen} mots clés, {max_key_words} conseillés")
    return problems


def limit_key_words(script: Script, max_key_words: int) -> None:
    """Keep the key words of the strongest moments of a script Claude just wrote: no new paid call for that."""
    chosen = [i for i, scene in enumerate(script.scenes) if (scene.emphasis or "").strip()]

    def rank(index: int) -> tuple[int, int]:
        beat = script.scenes[index].beat
        return (KEY_WORD_PRIORITY.index(beat) if beat in KEY_WORD_PRIORITY else len(KEY_WORD_PRIORITY), index)

    for index in sorted(chosen, key=rank)[max_key_words:]:
        script.scenes[index].emphasis = None


def peak_end_problems(script: Script) -> list[str]:
    """The peak-end rule (#113): the strongest image belongs to the turn and nothing comes after the payoff.

    What is remembered of an episode is mostly its most intense moment and its end (Fredrickson & Kahneman 1993,
    film clips: the transfer to short videos is to be checked). So ``crash_zoom``, the strongest move, is kept for
    the hook and the turn, and the payoff stays short, with its last line as the end. A scene after the payoff is
    already refused by the order of the beats (``validate_script``).
    """
    problems: list[str] = []
    for index, scene in enumerate(script.scenes):
        if scene.shot.camera == "crash_zoom" and scene.beat not in PEAK_BEATS:
            problems.append(
                f"scène {index} : crash_zoom hors du hook et du turn (beat « {scene.beat} ») : "
                "réserve l'image la plus forte à la scène du retournement"
            )
    payoff = [i for i, scene in enumerate(script.scenes) if scene.beat == "payoff"]
    if len(payoff) > PAYOFF_MAX_SCENES:
        problems.append(
            f"la chute s'étire sur {len(payoff)} scènes (maximum {PAYOFF_MAX_SCENES}) : la dernière phrase doit être "
            "la plus marquante, rien après"
        )
    return problems


#: In ``varied`` pacing, the scene before the payoff must have at least this many more words than the average
#: scene of the stakes (a plain « longer » that a script can really show).
VARIED_MIN_GAP_WORDS = 2


def pacing_problems(script: Script, pacing: str) -> list[str]:
    """What a ``varied`` script must fix (nothing for ``regular``): short stakes, a longer scene before the payoff."""
    from .script_models import spoken_words  # lazy: this module is imported by script_models' callers

    if pacing != "varied":
        return []
    lengths = [len(spoken_words(scene.text)) for scene in script.scenes]
    stakes = [n for scene, n in zip(script.scenes, lengths, strict=True) if scene.beat == "stakes"]
    payoff = next((i for i, scene in enumerate(script.scenes) if scene.beat == "payoff"), None)
    if not stakes or payoff is None or payoff < 1:
        return []
    mean = sum(stakes) / len(stakes)
    if lengths[payoff - 1] < mean + VARIED_MIN_GAP_WORDS:
        return [
            f"rythme varié : la scène {payoff - 1} (juste avant la chute) fait {lengths[payoff - 1]} mots ; "
            f"elle doit être plus longue que la moyenne de la montée de stakes ({mean:.0f} mots) d'au moins "
            f"{VARIED_MIN_GAP_WORDS} mots"
        ]
    return []
