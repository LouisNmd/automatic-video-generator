# connectors/: the only code that reaches a service or starts FFmpeg

**Imports**: `core/` only. An engine calls a connector; a test keeps HTTP clients and `ffmpeg` calls here.

A billed request is **never resent after a response** (a retry only when the connection could not be made, or after a 429 for clip creation). Check anything about an API, model, price or licence in the provider's documentation before relying on it. Prices are in `config/settings.yaml`, not here.

## Claude (`claude.py`, `LLMClient`)
- Models and effort come from the settings (`claude-sonnet-5-6` for writing and checks, `claude-haiku-5-5` for translation, proofreading and archive queries).
- Claude 5.x **rejects `temperature` and `top_p`** (400).
- Sonnet 5.6 always thinks and defaults to `medium` effort: `llm.effort` (default `high`) is sent with every call, **never to Haiku** (#453). A paused web search is resumed with system prompt, tools and earlier messages unchanged.
- French ⇄ English of what the person writes goes through `translation.py` only (#466): nothing is saved unless every text came back with its numbers.
- Use structured outputs (`parse`), not hand-parsed JSON. They are incompatible with citations, hence the fact-check's two calls.

## ElevenLabs (`elevenlabs.py`)
- Voice model `eleven_v4`. `/with-timestamps` with v4 is confirmed by public integrations, not the docs: on failure the pipeline falls back to edge-tts with a warning; `eleven_multilingual_v2` is the way back.
- v4 has **no speed or style setting**. `language_code` is sent for every model but `eleven_multilingual_v2`; the direction tag only to v3/v4.
- The default voice « Adam » is American and flat in French: point the user to `video-gen voices`.
- Music (`force_instrumental`, `music_length_ms` always sent) has no API on free plans.

## Gemini (`gemini.py`)
`gemini-3.1-flash-image` draws every character, key frame and layer drawing; up to 4 characters stay consistent from reference images.

## Clips (`clip_providers.py`)
WaveSpeedAI only (`WAVESPEED_API_KEY`; a key works after a first top-up). The key frame is uploaded (`media/uploads`) then sent as an `image` URL. Task creation is billed. Sand AI was removed (#452): a task left pending there is never recreated elsewhere without being asked.

## Others
- `ffmpeg.py`: FFmpeg needs libass; `ffprobe` is required too.
- `balances.py`: short timeouts, 2 tries, every failure a French status; free reads. Anthropic's Admin cost report is unavailable to individual accounts (checked 11 December 2026).
- `edge_tts.py`: free fallback voice. `wikimedia.py`: licences filtered by code, a User-Agent is required; only a passing overload is tried again (3 calls at most, #508), and the search route makes one attempt so that the screen waits and says why. `downloads.py`: HTTPS downloads checked by SHA-256.
