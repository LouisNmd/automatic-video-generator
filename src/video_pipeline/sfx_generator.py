"""Sound effects generated with ElevenLabs and kept in the folder shared by every video (ticket #152).

``generate_sfx`` writes a trial (MP3 + a ``.json`` note) in ``output/sons/``, next to ``output/voix/`` and never in
a run. ``keep_sfx`` cuts the silence around it, levels it like the sounds of the app (:mod:`sfx_audio`) and copies it
as a WAV into ``<folder>/<type>/``, where :func:`effects.sfx_variants` already looks first: a type with a sound there
replaces **every** sound of the app for that type. ``remove_sfx`` moves a sound to ``_retirés/``; nothing is deleted.

A call is billed: it is never sent twice after an answer was received (the SDK's own retries are turned off, only a
failure to connect, where nothing was sent, is tried again).
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import requests
from loguru import logger
from tenacity import retry, retry_if_exception_type, stop_after_attempt

from . import balances, costs, sfx_audio
from .config import Settings, data_path, missing_setting
from .effects import SFX_EXTENSIONS, SFX_KINDS

#: The screen's limits for the length of a sound (the API accepts 0.5 to 30 s).
MIN_SECONDS, MAX_SECONDS = 0.5, 10.0
DEFAULT_SECONDS = {"whoosh": 0.8, "impact": 1.0, "riser": 3.0}
#: Starting prompts, in English (the model understands it better), editable on the screen.
PROMPTS = {
    "whoosh": "A short, clean whoosh, fast air movement, no music, no voice.",
    "impact": "A single deep cinematic impact hit with a short tail, no music, no voice.",
    "riser": "A tension riser that builds up and ends abruptly at its peak, no music, no voice.",
}
RETIRED = "_retirés"
SAMPLES = "sons"
#: A sound longer than this has a badly placed hit (no peak is known for the user's sounds).
MAX_USER_SFX_SECONDS = 4.0
MODELS = ("eleven_text_to_sound_v3", "eleven_text_to_sound_v2")
FREE_TIER = "free"
FREE_WARNING = "Compte ElevenLabs gratuit : ces sons ne sont pas utilisables commercialement."
_SAFE = re.compile(r"[^A-Za-z0-9_.-]+")


def samples_dir(settings: Settings) -> Path:
    """Where the trials are written (``output/sons``)."""
    return settings.output_dir / SAMPLES


def shared_folder(settings: Settings) -> Path:
    """The folder shared by every video: the one of the settings (``assembler.sfx.folder``, #150) when there is
    one, else ``<working folder>/assets/sfx`` (which :func:`effects.sfx_variants` already reads)."""
    configured = str(getattr(settings.assembler.sfx, "folder", "") or "").strip()
    return Path(configured).expanduser() if configured else data_path("assets/sfx")


def check_request(kind: str, seconds: float, prompt: str) -> None:
    if kind not in SFX_KINDS:
        raise ValueError(f"Type de bruitage inconnu : {kind} (whoosh, impact ou riser).")
    if not MIN_SECONDS <= seconds <= MAX_SECONDS:
        raise ValueError(f"La durée doit être comprise entre {MIN_SECONDS:g} et {MAX_SECONDS:g} secondes.")
    if not prompt.strip():
        raise ValueError("Décrivez le son à générer.")


def explain(error: Exception) -> str:
    """The French sentence for a refused call: what happened and what to do."""
    status = getattr(error, "status_code", None)
    body = getattr(error, "body", None)
    detail = ""
    if isinstance(body, dict):
        inner = body.get("detail")
        detail = str(inner.get("message") if isinstance(inner, dict) else inner or "")
    if status == 401:
        return "ElevenLabs refuse la clé : vérifiez-la dans Réglages › Clés API."
    if status == 422:
        suffix = f" ({detail[:200]})" if detail else ""
        return f"ElevenLabs a refusé cette description : reformulez-la{suffix}."
    if status == 429:
        return "ElevenLabs limite les requêtes ou le quota est atteint : réessayez dans un moment."
    if status is not None:
        return f"ElevenLabs a répondu avec une erreur (code {status}) : réessayez plus tard."
    return f"Génération impossible : {error}"


@retry(stop=stop_after_attempt(2), retry=retry_if_exception_type(requests.ConnectionError), reraise=True)
def _call(settings: Settings, prompt: str, seconds: float, model: str) -> tuple[bytes, dict[str, str]]:
    """One request. Only a connection that could not be made is tried again (nothing was sent, nothing billed)."""
    import httpx
    from elevenlabs.client import ElevenLabs

    client = ElevenLabs(api_key=settings.elevenlabs_api_key)
    try:
        with client.text_to_sound_effects.with_raw_response.convert(
            text=prompt,
            duration_seconds=seconds,
            model_id=model,
            output_format="mp3_44100_128",
            request_options={"max_retries": 0},
        ) as raw:
            audio = b"".join(raw.data)
            headers = dict(raw.headers)
    except (httpx.ConnectError, httpx.ConnectTimeout) as error:
        raise requests.ConnectionError(str(error)) from error
    return audio, headers


def generate_sfx(settings: Settings, prompt: str, duration: float, kind: str, model: str | None = None) -> Path:
    """Generate one sound, write it in ``output/sons/`` with its note, and record the cost. Returns the MP3."""
    check_request(kind, duration, prompt)
    if not settings.elevenlabs_api_key:
        raise ValueError(missing_setting("ELEVENLABS_API_KEY"))
    model = model or settings.voice.sfx_model
    try:
        audio, headers = _call(settings, prompt.strip(), duration, model)
    except requests.ConnectionError as error:
        raise RuntimeError("ElevenLabs est inaccessible (réseau) : vérifiez la connexion et réessayez.") from error
    except Exception as error:
        raise RuntimeError(explain(error)) from error
    if not audio:
        raise RuntimeError("ElevenLabs n'a renvoyé aucun son : réessayez.")
    folder = samples_dir(settings)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"sfx_{kind}_{hashlib.sha256(audio).hexdigest()[:8]}.mp3"
    path.write_bytes(audio)
    try:
        seconds = sfx_audio_seconds(path)
    except Exception:  # a cost entry never fails the call
        seconds = duration
    costs.record_elevenlabs_sfx(settings, model, headers, seconds)
    tier = balances.elevenlabs_tier(requests.Session(), settings.elevenlabs_api_key, timeout=4.0)
    path.with_suffix(".json").write_text(
        json.dumps(
            {
                "kind": kind,
                "prompt": prompt.strip(),
                "model": model,
                "duration_requested": duration,
                "seconds": round(seconds, 2),
                "date": datetime.now().isoformat(timespec="seconds"),
                "tier": tier,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    logger.info(f"Bruitage généré : {path.name} ({seconds:.1f} s)")
    return path


def sfx_audio_seconds(path: Path) -> float:
    from .utils import probe_duration

    return probe_duration(path)


def sample_path(settings: Settings, name: str) -> Path:
    """The trial ``name`` of ``output/sons/``: a plain ``.mp3`` name really in that folder, else an error."""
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


def slug(prompt: str) -> str:
    """A short summary of the prompt for a file name: ASCII letters and digits, a few words."""
    plain = unicodedata.normalize("NFKD", prompt).encode("ascii", "ignore").decode("ascii").lower()
    words = re.findall(r"[a-z0-9]+", plain)[:4]
    return "_".join(words) or "son"


def keep_sfx(settings: Settings, sample: str, kind: str) -> Path:
    """Copy a trial into ``<folder>/<kind>/`` as a WAV: silence cut at both ends, levelled like the app's sounds."""
    if kind not in SFX_KINDS:
        raise ValueError(f"Type de bruitage inconnu : {kind} (whoosh, impact ou riser).")
    source = sample_path(settings, sample)
    note = read_note(source)
    digest = hashlib.sha256(source.read_bytes()).hexdigest()[:8]
    name = _SAFE.sub("", f"{kind}_{slug(str(note.get('prompt') or ''))}_{digest}.wav")
    target = shared_folder(settings) / kind / name
    sfx_audio.prepare_file(source, target, None, cut_silence=True)
    kept = {**note, "kind": kind, "kept": datetime.now().isoformat(timespec="seconds")}
    target.with_suffix(".json").write_text(json.dumps(kept, ensure_ascii=False, indent=2), encoding="utf-8")
    return target


def remove_sfx(settings: Settings, kind: str, name: str) -> Path:
    """Move a kept sound (and its note) to ``<folder>/<kind>/_retirés/``. Nothing is ever deleted."""
    if kind not in SFX_KINDS:
        raise ValueError(f"Type de bruitage inconnu : {kind} (whoosh, impact ou riser).")
    folder = (shared_folder(settings) / kind).resolve()
    source = (folder / name).resolve()
    if "/" in name or "\\" in name or source.parent != folder or not source.is_file():
        raise FileNotFoundError("Son introuvable.")
    retired = folder / RETIRED
    retired.mkdir(exist_ok=True)
    target = retired / source.name
    counter = 2
    while target.exists():
        target = retired / f"{source.stem}_{counter}{source.suffix}"
        counter += 1
    shutil.move(str(source), target)
    note = source.with_suffix(".json")
    if note.is_file():
        shutil.move(str(note), target.with_suffix(".json"))
    return target


@dataclass(frozen=True)
class KeptSound:
    kind: str
    name: str
    seconds: float
    prompt: str
    tier: str
    #: Longer than :data:`MAX_USER_SFX_SECONDS`: its hit risks being badly placed.
    too_long: bool


def list_kept(settings: Settings) -> list[KeptSound]:
    """The sounds of the shared folder, by type then name (``_retirés/`` and the notes are not listed)."""
    found: list[KeptSound] = []
    for kind in SFX_KINDS:
        folder = shared_folder(settings) / kind
        try:
            files = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in SFX_EXTENSIONS)
        except OSError:
            continue
        for path in files:
            try:
                seconds = round(sfx_audio_seconds(path), 2)
            except Exception:
                seconds = 0.0
            note = read_note(path)
            found.append(
                KeptSound(
                    kind,
                    path.name,
                    seconds,
                    str(note.get("prompt") or ""),
                    str(note.get("tier") or ""),
                    seconds > MAX_USER_SFX_SECONDS,
                )
            )
    return found
