"""Sound generation with ElevenLabs: the call, its errors and its cost (#152).

The library of whooshes and impacts is gone (#285); this core is kept for the ambience of a scene (#276).
``generate_sfx`` writes a sound (MP3 + a ``.json`` note) in ``output/sons/``.

A call is billed: it is never sent twice after an answer was received (the SDK's own retries are turned off, only a
failure to connect, where nothing was sent, is tried again).
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path

import requests
from loguru import logger
from tenacity import retry, retry_if_exception_type, stop_after_attempt

from . import balances, costs
from .config import Settings, missing_setting

#: The limits of the API for the length of a sound (seconds).
MIN_SECONDS, MAX_SECONDS = 0.5, 30.0
SAMPLES = "sons"
MODELS = ("eleven_text_to_sound_v3", "eleven_text_to_sound_v2")
FREE_TIER = "free"
FREE_WARNING = "Compte ElevenLabs gratuit : ces sons ne sont pas utilisables commercialement."


def samples_dir(settings: Settings) -> Path:
    """Where the sounds are written (``output/sons``)."""
    return settings.output_dir / SAMPLES


def check_request(seconds: float, prompt: str) -> None:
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


def generate_sfx(settings: Settings, prompt: str, duration: float, model: str | None = None) -> Path:
    """Generate one sound, write it in ``output/sons/`` with its note, and record the cost. Returns the MP3."""
    check_request(duration, prompt)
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
    path = folder / f"sfx_{hashlib.sha256(audio).hexdigest()[:8]}.mp3"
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
