"""Sound generation with ElevenLabs: the call, its errors and its cost (#152).

The library of whooshes and impacts is gone (#285); this core is kept for the ambience of a scene (#276).
The sounds themselves are made and written by :mod:`.ambience`.

A call is billed: it is never sent twice after an answer was received (the SDK's own retries are turned off, only a
failure to connect, where nothing was sent, is tried again).
"""

from __future__ import annotations

import requests
from tenacity import retry, retry_if_exception_type, stop_after_attempt

from .core.config import Settings

#: The limits of the API for the length of a sound (seconds).
MIN_SECONDS, MAX_SECONDS = 0.5, 30.0
FREE_WARNING = "Compte ElevenLabs gratuit : ces sons ne sont pas utilisables commercialement."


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
