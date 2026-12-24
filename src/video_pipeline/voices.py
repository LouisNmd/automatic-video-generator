"""Find a natural French voice in the ElevenLabs Voice Library, add it, and try it on a sample."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .core.config import Settings, missing_setting
from .voice_generator import VoiceGenerator, compose_take

SAMPLE = (
    "Ce roi a tout quitté par amour. Et ce n'était pas la guerre qui l'a fait tomber. "
    "Janvier 1936 : Edward VIII devient roi d'Angleterre… Mais il aime Wallis Simpson."
)


def _client(settings: Settings) -> Any:
    if not settings.elevenlabs_api_key:
        raise ValueError(missing_setting("ELEVENLABS_API_KEY"))
    from elevenlabs.client import ElevenLabs

    return ElevenLabs(api_key=settings.elevenlabs_api_key)


def search_voices(
    settings: Settings, gender: str = "male", search: str | None = None, count: int = 15
) -> list[dict[str, Any]]:
    """Most used French voices of the Voice Library (native speakers, narration first)."""
    response = _client(settings).voices.get_shared(
        language=settings.voice.language,
        gender=gender or None,
        search=search or None,
        page_size=count,
        sort="usage_character_count_1y",
    )
    return [voice.model_dump() if hasattr(voice, "model_dump") else dict(voice) for voice in response.voices]


def format_voice(n: int, voice: dict[str, Any]) -> str:
    labels = [voice.get(k) for k in ("accent", "age", "descriptive", "use_case")]
    details = ", ".join(str(label).replace("_", " ") for label in labels if label)
    description = " ".join(str(voice.get("description") or "").split())[:140]
    lines = [f"{n}. {voice.get('name', '?')} ({details})"]
    if description:
        lines.append(f"   {description}")
    if voice.get("free_users_allowed") is False:
        lines.append("   réservée aux offres payantes")
    lines.append(f"   écouter : {voice.get('preview_url', '')}")
    lines.append(f"   ajouter : video-gen voices --add {voice.get('public_owner_id')} {voice.get('voice_id')}")
    return "\n".join(lines)


def add_voice(settings: Settings, public_owner_id: str, voice_id: str, name: str = "") -> str:
    """Add a Voice Library voice to the account; return the voice ID to put in ``ELEVENLABS_VOICE_ID``."""
    result = _client(settings).voices.share(public_owner_id, voice_id, new_name=name or f"video-gen {voice_id[:6]}")
    return str(getattr(result, "voice_id", voice_id))


def samples_dir(settings: Settings) -> Path:
    """Where voice samples are written (``output/voix``, next to the runs; not a run itself)."""
    return settings.output_dir / "voix"


def voice_sample(settings: Settings, voice_id: str, output_dir: Path, text: str = SAMPLE) -> Path:
    """Read ``text`` with ``voice_id`` and the current voice settings (~200 characters spent)."""
    generator = VoiceGenerator(settings)
    audio, _ = generator.synthesize(compose_take([text], generator.direction), voice_id)
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"voix_{voice_id}_{settings.voice.elevenlabs_model}.mp3"
    path.write_bytes(audio)
    (output_dir / f"{path.stem}.json").write_text(
        json.dumps({"voice_id": voice_id, "voice": settings.voice.model_dump()}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return path
