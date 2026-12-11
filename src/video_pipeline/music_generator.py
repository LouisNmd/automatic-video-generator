"""Instrumental music generated with Eleven Music and kept in the music folder (ticket #153).

A trial is written in ``output/musiques/`` (``musique_<hash>.mp3`` + a ``.json`` note) and nothing else changes until
the user keeps it: the file is then copied, as it is, into the music folder of the settings
(``assembler.music_folder``, #150), where every video can choose it (``user:<name>``). The level is not touched: the
assembly already brings every music to -20 LUFS.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import requests
from loguru import logger
from tenacity import retry, retry_if_exception_type, stop_after_attempt

from . import balances, costs, music, user_folders
from .config import Settings, data_path, missing_setting

MIN_SECONDS, MAX_SECONDS = 15, 90
MODELS = ("music_v2_5", "music_v2", "music_v1")
SAMPLES = "musiques"
RETIRED = "_retirées"
#: Where the app creates the music folder when the user has not chosen one (inside the working folder).
DEFAULT_FOLDER = "assets/musiques"
FREE_TIER = "free"
NO_FREE_TIER = (
    "ElevenLabs réserve la génération de musique par API aux offres payantes : "
    "passez à une offre Starter ou supérieure pour en créer."
)
LICENCE_NOTE = (
    "Instrumental. Usage commercial permis sur les offres payantes ElevenLabs (hors cinéma, télé, radio et jeux de "
    "studio). Vérifiez les conditions de votre offre."
)
#: Always appended: lyrics sung over the voice make the story harder to follow (#107).
_BRIEF = (
    "Background music for a short documentary about history: restrained, no intrusive melody, leaves room for a "
    "voice-over, instrumental, no vocals."
)
#: Starting prompts, in English, one per mood of the catalogue. Starting points to calibrate at the first real run.
PROMPTS = {
    "Mystère": f"{_BRIEF} Mysterious and slow, soft low strings and a faint pad, a sense of something hidden.",
    "Tension": f"{_BRIEF} Tense and slowly building, pulsing low notes, subtle percussion, never loud.",
    "Léger et curieux": f"{_BRIEF} Light and curious, gentle pizzicato and soft marimba, playful but discreet.",
    "Épique": f"{_BRIEF} Epic and solemn, slow orchestral swell, low brass and strings, grand but not overwhelming.",
}
_SAFE = re.compile(r"[^\w .-]+")
_FORMAT_REFUSED = re.compile(r"output[_ ]?format", re.IGNORECASE)


def samples_dir(settings: Settings) -> Path:
    """Where the trials are written (``output/musiques``), next to ``output/voix``."""
    return settings.output_dir / SAMPLES


def check_request(seconds: float, prompt: str, model: str | None = None) -> None:
    if not MIN_SECONDS <= seconds <= MAX_SECONDS:
        raise ValueError(f"La durée doit être comprise entre {MIN_SECONDS} et {MAX_SECONDS} secondes.")
    if not prompt.strip():
        raise ValueError("Décrivez la musique à générer.")
    if model is not None and model not in MODELS:
        raise ValueError(f"Modèle de musique inconnu : {model} ({', '.join(MODELS)}).")


def explain(error: Exception) -> str:
    """The French sentence for a refused call: what happened and what to do."""
    status = getattr(error, "status_code", None)
    body = getattr(error, "body", None)
    detail = ""
    if isinstance(body, dict):
        inner = body.get("detail")
        detail = str(inner.get("message") if isinstance(inner, dict) else inner or "")
    lowered = detail.lower()
    if status == 401:
        return "ElevenLabs refuse la clé : vérifiez-la dans Réglages › Clés API."
    if status == 402 or (status == 403 and ("paid" in lowered or "plan" in lowered or "subscription" in lowered)):
        return NO_FREE_TIER
    if status == 422:
        suffix = f" ({detail[:200]})" if detail else ""
        return f"ElevenLabs a refusé cette description : reformulez-la sans nom d'artiste ni de chanson{suffix}."
    if status == 429 and ("quota" in lowered or ("limit" in lowered and "month" in lowered)):
        return "Le quota mensuel de musique de votre offre ElevenLabs est atteint : attendez le mois prochain."
    if status == 429:
        return "ElevenLabs limite les requêtes ou le quota est atteint : réessayez dans un moment."
    if status is not None:
        return f"ElevenLabs a répondu avec une erreur (code {status}) : réessayez plus tard."
    return f"Génération impossible : {error}"


@retry(stop=stop_after_attempt(2), retry=retry_if_exception_type(requests.ConnectionError), reraise=True)
def _call(
    settings: Settings, prompt: str, seconds: float, model: str, output_format: str
) -> tuple[bytes, dict[str, str]]:
    """One request. Only a connection that could not be made is tried again (nothing was sent, nothing billed).

    ``force_instrumental`` and ``music_length_ms`` are always sent: no sung words, and a length known for the cost.
    """
    import httpx
    from elevenlabs.client import ElevenLabs

    client = ElevenLabs(api_key=settings.elevenlabs_api_key)
    try:
        with client.music.with_raw_response.compose(
            prompt=prompt,
            music_length_ms=round(seconds * 1000),
            model_id=model,
            force_instrumental=True,
            output_format=output_format,
            request_options={"max_retries": 0},
        ) as raw:
            audio = b"".join(raw.data)
            headers = dict(raw.headers)
    except (httpx.ConnectError, httpx.ConnectTimeout) as error:
        raise requests.ConnectionError(str(error)) from error
    return audio, headers


def _format_was_refused(error: Exception) -> bool:
    """A 400 or 422 that speaks about the output format (the 192 kbit/s MP3 may depend on the plan)."""
    if getattr(error, "status_code", None) not in (400, 422):
        return False
    return bool(_FORMAT_REFUSED.search(str(getattr(error, "body", "") or "")))


def generate_music(settings: Settings, prompt: str, seconds: float, model: str | None = None) -> Path:
    """Generate one instrumental music, write it in ``output/musiques/`` with its note, record the cost."""
    check_request(seconds, prompt, model)
    if not settings.elevenlabs_api_key:
        raise ValueError(missing_setting("ELEVENLABS_API_KEY"))
    model = model or settings.music.model
    tier = balances.elevenlabs_tier(requests.Session(), settings.elevenlabs_api_key, timeout=4.0)
    if tier == FREE_TIER:
        raise RuntimeError(NO_FREE_TIER)
    try:
        try:
            audio, headers = _call(settings, prompt.strip(), seconds, model, "auto")
        except Exception as error:
            if not _format_was_refused(error):
                raise
            # A refused request is not billed: once, in the format every plan has.
            logger.warning("Format de sortie refusé par ElevenLabs : nouvel essai en mp3_44100_128")
            audio, headers = _call(settings, prompt.strip(), seconds, model, "mp3_44100_128")
    except requests.ConnectionError as error:
        raise RuntimeError("ElevenLabs est inaccessible (réseau) : vérifiez la connexion et réessayez.") from error
    except Exception as error:
        raise RuntimeError(explain(error)) from error
    if not audio:
        raise RuntimeError("ElevenLabs n'a renvoyé aucune musique : réessayez.")
    folder = samples_dir(settings)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"musique_{hashlib.sha256(audio).hexdigest()[:8]}.mp3"
    path.write_bytes(audio)
    costs.record_elevenlabs_music(settings, model, headers, seconds)
    lowered = {k.lower(): v for k, v in headers.items()}
    path.with_suffix(".json").write_text(
        json.dumps(
            {
                "prompt": prompt.strip(),
                "model": model,
                "seconds_requested": seconds,
                "date": datetime.now().isoformat(timespec="seconds"),
                "tier": tier,
                "song_id": lowered.get("song-id", ""),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    logger.info(f"Musique générée : {path.name} ({seconds:g} s demandées)")
    return path


def sample_path(settings: Settings, name: str) -> Path:
    """The trial ``name`` of ``output/musiques/``: a plain ``.mp3`` name really in that folder, else an error."""
    folder = samples_dir(settings).resolve()
    target = (folder / name).resolve()
    if (
        "/" in name
        or "\\" in name
        or not name.endswith(".mp3")
        or not target.is_relative_to(folder)
        or not target.is_file()
    ):
        raise FileNotFoundError("Essai introuvable.")
    return target


def read_note(path: Path) -> dict[str, Any]:
    try:
        note = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return note if isinstance(note, dict) else {}


def default_folder() -> Path:
    """The folder the app creates when no music folder is set: ``<working folder>/assets/musiques``."""
    return data_path(DEFAULT_FOLDER)


def music_folder(settings: Settings) -> Path | None:
    """The music folder of the settings, or None when there is none yet."""
    return user_folders.expand(settings.assembler.music_folder)


def clean_title(title: str) -> str:
    """A file name from a title: letters (any language), digits, spaces and ``_ . -``; never hidden or empty."""
    text = _SAFE.sub("", title).strip(" .")
    return re.sub(r"\s+", " ", text)[:80].strip(" .") or "Musique"


def proposed_title(mood_or_prompt: str) -> str:
    """The title offered on the screen: the mood (or ``Musique``) and today's date."""
    return f"{clean_title(mood_or_prompt)} {datetime.now().date().isoformat()}"


def keep_music(settings: Settings, sample: str, title: str, folder: Path | None = None) -> Path:
    """Copy a trial, as it is, into the music folder as ``<title>.mp3`` (and its note), never over a file.

    ``folder`` is the folder to use when the settings have none (the caller then writes it in the settings).
    """
    source = sample_path(settings, sample)
    target_folder = music_folder(settings) or folder
    if target_folder is None:
        raise ValueError("Aucun dossier de musiques n'est réglé : réglez-le dans Réglages › Montage.")
    target_folder.mkdir(parents=True, exist_ok=True)
    stem = clean_title(title)
    target, counter = target_folder / f"{stem}.mp3", 2
    while target.exists() or target.with_suffix(".json").exists():
        target = target_folder / f"{stem} {counter}.mp3"
        counter += 1
    shutil.copyfile(source, target)
    note = {**read_note(source), "title": target.stem, "kept": datetime.now().isoformat(timespec="seconds")}
    target.with_suffix(".json").write_text(json.dumps(note, ensure_ascii=False, indent=2), encoding="utf-8")
    return target


@dataclass(frozen=True)
class KeptMusic:
    name: str
    title: str
    seconds: float
    prompt: str
    tier: str
    #: Id of the music at the Montage (``user:<name>``).
    id: str


def list_kept(settings: Settings) -> list[KeptMusic]:
    """The generated musics of the music folder: its files that have a note written by :func:`keep_music`."""
    tracks, _ = music.list_user_music(settings)
    found: list[KeptMusic] = []
    for track in tracks:
        note = read_note(track.path)
        if not note.get("kept"):
            continue
        found.append(
            KeptMusic(
                track.name,
                track.title,
                music.track_duration(track.path),
                str(note.get("prompt") or ""),
                str(note.get("tier") or ""),
                track.id,
            )
        )
    return found


def remove_music(settings: Settings, name: str) -> Path:
    """Move a kept music (and its note) to ``<folder>/_retirées/``. Nothing is ever deleted."""
    folder = music_folder(settings)
    known = {k.name for k in list_kept(settings)}
    if folder is None or name not in known:  # the name is only compared with the list, never joined blindly
        raise FileNotFoundError("Musique introuvable.")
    source = folder / name
    retired = folder / RETIRED
    retired.mkdir(exist_ok=True)
    target, counter = retired / source.name, 2
    while target.exists():
        target = retired / f"{source.stem} {counter}{source.suffix}"
        counter += 1
    shutil.move(str(source), target)
    note = source.with_suffix(".json")
    if note.is_file():
        shutil.move(str(note), target.with_suffix(".json"))
    return target
