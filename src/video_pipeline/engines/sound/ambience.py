"""One background sound by scene (ticket #276): « des mouettes », « le craquement d'un bateau »…

The person types the sound in French; Claude Haiku translates it, ElevenLabs makes it, long enough for the scene, and
the edit mixes it under the voice. ``<run>/ambiance/index.json`` keeps, by scene (0-based), what was typed and sent.

Money rules: a call is only made when asked for, the same English text, length and model never pay twice (a removed
or replaced sound is found again), and nothing is deleted: old files go to ``_remplacés/`` or ``_retirés/``.
"""

from __future__ import annotations

import contextlib
import json
import re
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from loguru import logger
from pydantic import BaseModel, Field

from ...connectors import balances, elevenlabs
from ...connectors.claude import LLMClient
from ...connectors.ffmpeg import probe_duration
from ...core import costs, events
from ...core import run_state as rs
from ...core.config import Settings, missing_setting
from ...core.files import write_json_atomic
from ...core.hashing import sha256_file, sha256_json
from ...core.run_lock import run_lock
from ...core.timeline import Timeline
from ..montage.effects import Background
from . import sfx_generator

FOLDER = "ambiance"
REPLACED, RETIRED = "_remplacés", "_retirés"
MAX_TEXT_CHARS = 200
#: Added by the code to every English description: the model must not add it, nor music, nor speech.
SUFFIX = "continuous ambience, no music, no voice"
CREDIT = "Bruitages générés par IA (ElevenLabs)"
NO_VOICE = "Générez d'abord la voix : la durée de la scène n'est pas connue."
#: Silence after the scene's end that the generated sound covers, so that its fade-out is never cut short.
EXTRA_SECONDS = 0.5

_SYSTEM = (
    "You translate a French description of a sound into one short English description for a sound generation model. "
    "Describe only what is heard, in a few words, without quotes. A text already in English comes back almost "
    "unchanged. Do not mention music, voices or ambience."
)


class _Translation(BaseModel):
    english: str


class Entry(BaseModel):
    """The background sound of one scene."""

    #: What the person typed last.
    texte: str = ""
    #: The text the current file was made from (empty without a file).
    texte_genere: str = ""
    anglais: str = ""
    #: False when the translation failed and the typed text was sent as it was.
    traduit: bool = True
    modele: str = ""
    secondes: float = 0.0
    cle: str = ""
    #: Relative to the run; never an absolute path.
    fichier: str = ""
    sha256: str = ""
    date: str = ""
    actif: bool = True
    #: Subscription of the ElevenLabs account when the sound was made (``free``: not usable commercially).
    compte: str = ""


class Index(BaseModel):
    scenes: dict[str, Entry] = Field(default_factory=dict)

    @classmethod
    def load(cls, run_dir: Path) -> Index:
        """Tolerant: a missing or hand-broken file means « no background sound »."""
        try:
            return cls.model_validate(json.loads((run_dir / rs.AMBIENCE).read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return cls()

    def save(self, run_dir: Path) -> None:
        (run_dir / FOLDER).mkdir(parents=True, exist_ok=True)
        write_json_atomic(run_dir / rs.AMBIENCE, self.model_dump())


@dataclass(frozen=True)
class Task:
    """What generating the sound of one scene takes."""

    scene: int
    text: str
    seconds: float
    model: str
    #: A translation is needed (paid, a fraction of a cent).
    translate: bool
    #: A call to ElevenLabs is needed (else the sound is already there or in an archive).
    generate: bool


def scene_file(run_dir: Path, entry: Entry) -> Path | None:
    """The file of an entry, only when it really is inside the run's ``ambiance/`` folder."""
    if not entry.fichier:
        return None
    folder = (run_dir / FOLDER).resolve()
    target = (run_dir / entry.fichier).resolve()
    return target if target.is_relative_to(folder) and target.is_file() else None


def clean_text(text: str) -> str:
    text = " ".join(text.split())
    if not text:
        raise ValueError("Décrivez le son à générer (champ « Bruitage de la scène »).")
    if len(text) > MAX_TEXT_CHARS:
        raise ValueError(f"La description fait {len(text)} caractères, {MAX_TEXT_CHARS} au plus.")
    return text


def scene_durations(run_dir: Path) -> list[float]:
    """The length of every scene, from the voice (empty without it)."""
    try:
        return [scene.duration for scene in Timeline.load(run_dir / rs.TIMELINE).scenes]
    except (OSError, ValueError):
        return []


def sound_seconds(duration: float) -> float:
    """The length asked for a scene lasting ``duration``: a little longer, within the limits of the API."""
    wanted = round(duration + EXTRA_SECONDS, 1)
    return min(max(wanted, sfx_generator.MIN_SECONDS), sfx_generator.MAX_SECONDS)


def _key(english: str, seconds: float, model: str) -> str:
    return sha256_json([english, seconds, model], ensure_ascii=False, sort_keys=False, default=None)[:16]


def _archived(run_dir: Path, scene: int, key: str) -> Path | None:
    for folder in (REPLACED, RETIRED):
        found = sorted((run_dir / FOLDER / folder).glob(f"scene_{scene:02d}_{key}*.mp3"))
        if found:
            return found[-1]
    return None


def task_for(run_dir: Path, settings: Settings, scene: int, text: str | None, force: bool = False) -> Task:
    """What generating scene ``scene`` would do, without any call. ``text`` None = the stored one.

    Raises:
        ValueError: with a French message (no voice, unknown scene, empty text).
    """
    durations = scene_durations(run_dir)
    if not durations:
        raise ValueError(NO_VOICE)
    if not 0 <= scene < len(durations):
        raise ValueError(f"Scène {scene + 1} inconnue (la vidéo en a {len(durations)}).")
    entry = Index.load(run_dir).scenes.get(str(scene)) or Entry()
    text = clean_text(entry.texte if text is None else text)
    seconds, model = sound_seconds(durations[scene]), settings.voice.sfx_model
    translate = not (entry.anglais and entry.traduit and entry.texte_genere == text)
    generate = True
    if not force and not translate:
        key = _key(entry.anglais, seconds, model)
        present = key == entry.cle and scene_file(run_dir, entry) is not None
        generate = not (present or _archived(run_dir, scene, key))
    return Task(scene, text, seconds, model, translate, generate)


def short_sounds(run_dir: Path) -> list[tuple[int, str]]:
    """Used sounds that stop before the end of their scene (the voice changed since): never looped."""
    durations = scene_durations(run_dir)
    found: list[tuple[int, str]] = []
    for scene, (_path, entry) in sorted(used(run_dir).items()):
        if scene < len(durations) and entry.secondes < durations[scene] - 0.05:
            if durations[scene] > sfx_generator.MAX_SECONDS:
                advice = f"un bruitage ne dépasse pas {sfx_generator.MAX_SECONDS:g} s"
            else:
                advice = "« Régénérer » le refait à la bonne durée"
            message = (
                f"Bruitage plus court que la scène ({entry.secondes:g} s pour {durations[scene]:.1f} s) : {advice}."
            )
            found.append((scene, message))
    return found


def missing_scenes(run_dir: Path) -> list[int]:
    """Scenes with a typed text and no sound."""
    entries = Index.load(run_dir).scenes
    return sorted(
        int(key) for key, entry in entries.items() if key.isdigit() and entry.texte and not scene_file(run_dir, entry)
    )


def _translate(settings: Settings, text: str) -> tuple[str, bool]:
    """The English description, and whether it was translated (else the typed text is sent)."""
    try:
        answer = LLMClient(settings).parse(
            _SYSTEM, text, _Translation, model=settings.assembler.ambience.translate_model, max_tokens=1000
        )
        english = " ".join(answer.english.split()).strip(" .\"'")
        english = re.sub(rf",?\s*{re.escape(SUFFIX)}$", "", english)[:MAX_TEXT_CHARS]
        if english:
            return f"{english}, {SUFFIX}", True
    except Exception as e:  # a network error or a quota never blocks the sound: the typed text is sent
        logger.warning(f"Traduction du bruitage impossible, le texte tapé est envoyé : {e}")
    return f"{text}, {SUFFIX}", False


def _archive(run_dir: Path, scene: int, entry: Entry, folder: str) -> None:
    """Move the current file of a scene to ``_remplacés`` or ``_retirés``: nothing is deleted."""
    source = scene_file(run_dir, entry)
    if source is None:
        return
    target_dir = run_dir / FOLDER / folder
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"scene_{scene:02d}_{entry.cle}.mp3"
    counter = 2
    while target.exists():
        target = target_dir / f"scene_{scene:02d}_{entry.cle}_{counter}.mp3"
        counter += 1
    shutil.move(str(source), target)


def _request(settings: Settings, english: str, task: Task) -> tuple[bytes, dict[str, str]]:
    """One ElevenLabs call: never sent twice after an answer (see :mod:`.connectors.elevenlabs`)."""
    try:
        audio, headers = elevenlabs.sound(settings, english, task.seconds, task.model)
    except elevenlabs.Unreachable as error:
        raise RuntimeError("ElevenLabs est inaccessible (réseau) : vérifiez la connexion et réessayez.") from error
    except Exception as error:
        raise RuntimeError(elevenlabs.explain_sound(error)) from error
    if not audio:
        raise RuntimeError("ElevenLabs n'a renvoyé aucun son : réessayez.")
    return audio, headers


def _make(settings: Settings, run_dir: Path, task: Task, force: bool) -> Entry:
    """Generate (or find again) the sound of one scene and store it in the index."""
    entry = Index.load(run_dir).scenes.get(str(task.scene)) or Entry()
    with costs.context(run_dir, "sfx"), costs.scene(task.scene):
        english, translated = _translate(settings, task.text) if task.translate else (entry.anglais, True)
        key = _key(english, task.seconds, task.model)
        target = run_dir / FOLDER / f"scene_{task.scene:02d}.mp3"
        tier = entry.compte
        current = key == entry.cle and scene_file(run_dir, entry) is not None
        found = _archived(run_dir, task.scene, key)
        if force or not (current or found):
            if not settings.elevenlabs_api_key:
                raise ValueError(missing_setting("ELEVENLABS_API_KEY"))
            audio, headers = _request(settings, english, task)
            _archive(run_dir, task.scene, entry, REPLACED)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(audio)
            seconds = task.seconds
            with contextlib.suppress(Exception):  # a cost entry never fails the call
                seconds = probe_duration(target)
            costs.record_elevenlabs_sfx(settings, task.model, headers, seconds)
            tier = balances.elevenlabs_tier(balances.new_session(), settings.elevenlabs_api_key, timeout=4.0)
        elif not current and found is not None:  # already paid once: brought back
            _archive(run_dir, task.scene, entry, REPLACED)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(found, target)
    updated = Entry(
        texte=task.text,
        texte_genere=task.text,
        anglais=english,
        traduit=translated,
        modele=task.model,
        secondes=task.seconds,
        cle=key,
        fichier=f"{FOLDER}/{target.name}",
        sha256=sha256_file(target),
        date=datetime.now().isoformat(timespec="seconds"),
        actif=entry.actif,
        compte=tier,
    )
    index = Index.load(run_dir)
    index.scenes[str(task.scene)] = updated
    index.save(run_dir)
    return updated


def generate(settings: Settings, run_dir: Path, scene: int, text: str | None = None, force: bool = False) -> Entry:
    """The background sound of scene ``scene``, under ``run.lock``. ``force``: a new draw, deliberately paid again."""
    run_dir = run_dir.resolve()
    with run_lock(run_dir, "ambience"):
        task = task_for(run_dir, settings, scene, text, force)
        events.scene("ambience", scene, "started")
        entry = _make(settings, run_dir, task, force)
        events.scene("ambience", scene, "done", detail=f"{entry.secondes:g} s")
        return entry


def generate_missing(settings: Settings, run_dir: Path) -> list[int]:
    """Every scene with a text and no sound."""
    done = missing_scenes(run_dir.resolve())
    for scene in done:
        generate(settings, run_dir, scene)
    return done


def update(run_dir: Path, scene: int, text: str | None = None, enabled: bool | None = None) -> None:
    """Keep a typed text or the « used in the video » box (free)."""
    with run_lock(run_dir, "ambience"):
        index = Index.load(run_dir)
        entry = index.scenes.get(str(scene)) or Entry()
        if text is not None:
            entry.texte = " ".join(text.split())[:MAX_TEXT_CHARS]
        if enabled is not None:
            entry.actif = enabled
        index.scenes[str(scene)] = entry
        index.save(run_dir)


def remove(run_dir: Path, scene: int) -> None:
    """Take the sound of a scene out of the video: its file goes to ``_retirés/``."""
    with run_lock(run_dir, "ambience"):
        index = Index.load(run_dir)
        entry = index.scenes.pop(str(scene), None)
        if entry is None:
            return
        _archive(run_dir, scene, entry, RETIRED)
        index.save(run_dir)


def removed(run_dir: Path, scene: int) -> bool:
    return any((run_dir / FOLDER / RETIRED).glob(f"scene_{scene:02d}_*.mp3"))


def write_credit(run_dir: Path) -> None:
    """Keep the « Bruitages générés par IA » line of ``credits.txt`` in step with the sounds of the video."""
    path = run_dir / "credits.txt"
    before = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    lines = [line for line in before if line != CREDIT]
    if used(run_dir):
        lines.append(CREDIT)
    if lines != before:
        path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def used(run_dir: Path) -> dict[int, tuple[Path, Entry]]:
    """The sounds that go in the video: by scene, ticked and with their file."""
    found: dict[int, tuple[Path, Entry]] = {}
    for key, entry in Index.load(run_dir).scenes.items():
        path = scene_file(run_dir, entry)
        if key.isdigit() and entry.actif and path is not None:
            found[int(key)] = (path, entry)
    return found


def background_of(run_dir: Path, timeline: Timeline, index: int) -> Background | None:
    """The sound of one scene heard on its own (preview): from the first instant."""
    found = used(run_dir).get(index)
    if found is None or index >= len(timeline.scenes):
        return None
    path, entry = found
    length = entry.secondes
    with contextlib.suppress(Exception):
        length = probe_duration(path)
    return Background(path, 0.0, min(length, timeline.scenes[index].duration))


def backgrounds(run_dir: Path, timeline: Timeline) -> list[Background]:
    """Where every used sound goes: from the start of its scene, never past its end."""
    sounds = used(run_dir)
    found: list[Background] = []
    start = 0.0
    for position, scene in enumerate(timeline.scenes):
        if position in sounds:
            path, entry = sounds[position]
            length = entry.secondes
            with contextlib.suppress(Exception):
                length = probe_duration(path)
            found.append(Background(path, start, min(length, scene.duration)))
        start += scene.duration
    return found
