"""Everything said to ElevenLabs: speech with timings, the voice library, sound effects and music.

The retry policies differ on purpose. A sound or a music is billed: it is only tried again when the connection could
not be made (nothing was sent), and the SDK's own retries are turned off. The speech keeps its own two attempts.
The SDK is imported late: it counts in the time the app takes to open.
"""

from __future__ import annotations

import base64
from collections.abc import Callable
from typing import Any

import requests
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from ..core.config import Settings, missing_setting

FREE_TIER = "free"


NO_FREE_TIER = (
    "ElevenLabs réserve la génération de musique par API aux offres payantes : "
    "passez à une offre Starter ou supérieure pour en créer."
)


class Unreachable(requests.ConnectionError):
    """ElevenLabs could not be reached: nothing was sent, nothing is billed."""


def make_client(api_key: str) -> Any:
    """The only place that builds the SDK's client."""
    # Late: a heavy SDK.
    from elevenlabs.client import ElevenLabs

    return ElevenLabs(api_key=api_key)


def voice_settings(**values: Any) -> Any:
    # Late: a heavy SDK.
    from elevenlabs import VoiceSettings

    return VoiceSettings(**values)


@retry(stop=stop_after_attempt(2), wait=wait_exponential(multiplier=1, min=2, max=8), reraise=True)
def speech(
    api_key: str, options: dict[str, Any], on_answer: Callable[[dict[str, str]], None]
) -> tuple[bytes, tuple[list[str], list[float], list[float]] | None]:
    """One ``convert_with_timestamps``: the audio, then the characters with their start and end times.

    ``on_answer`` receives the headers as soon as the answer is there (the billed characters are only in them).
    """
    raw = make_client(api_key).text_to_speech.with_raw_response.convert_with_timestamps(**options)
    response = raw.data
    on_answer(dict(raw.headers))
    audio = base64.b64decode(response.audio_base_64)
    timing = response.alignment
    if timing is None:
        return audio, None
    return audio, (
        list(timing.characters),
        list(timing.character_start_times_seconds),
        list(timing.character_end_times_seconds),
    )


def _library(settings: Settings) -> Any:
    if not settings.elevenlabs_api_key:
        raise ValueError(missing_setting("ELEVENLABS_API_KEY"))
    return make_client(settings.elevenlabs_api_key)


def search_voices(
    settings: Settings, gender: str = "male", search: str | None = None, count: int = 15
) -> list[dict[str, Any]]:
    """Most used French voices of the Voice Library (native speakers, narration first)."""
    response = _library(settings).voices.get_shared(
        language=settings.voice.language,
        gender=gender or None,
        search=search or None,
        page_size=count,
        sort="usage_character_count_1y",
    )
    return [voice.model_dump() if hasattr(voice, "model_dump") else dict(voice) for voice in response.voices]


def add_voice(settings: Settings, public_owner_id: str, voice_id: str, name: str = "") -> str:
    """Add a Voice Library voice to the account; return the voice ID to put in ``ELEVENLABS_VOICE_ID``."""
    result = _library(settings).voices.share(public_owner_id, voice_id, new_name=name or f"video-gen {voice_id[:6]}")
    return str(getattr(result, "voice_id", voice_id))


def explain_sound(error: Exception) -> str:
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


@retry(stop=stop_after_attempt(2), retry=retry_if_exception_type(Unreachable), reraise=True)
def sound(settings: Settings, prompt: str, seconds: float, model: str) -> tuple[bytes, dict[str, str]]:
    """One request. Only a connection that could not be made is tried again (nothing was sent, nothing billed)."""
    # Late: a heavy SDK.
    import httpx

    client = make_client(settings.elevenlabs_api_key)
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
        raise Unreachable(str(error)) from error
    return audio, headers


def explain_music(error: Exception) -> str:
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


@retry(stop=stop_after_attempt(2), retry=retry_if_exception_type(Unreachable), reraise=True)
def music(
    settings: Settings, prompt: str, seconds: float, model: str, output_format: str
) -> tuple[bytes, dict[str, str]]:
    """One request. Only a connection that could not be made is tried again (nothing was sent, nothing billed).

    ``force_instrumental`` and ``music_length_ms`` are always sent: no sung words, and a length known for the cost.
    """
    # Late: a heavy SDK.
    import httpx

    client = make_client(settings.elevenlabs_api_key)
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
        raise Unreachable(str(error)) from error
    return audio, headers
