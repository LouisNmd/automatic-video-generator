# engines/voice/: narration and word timings

**Imports**: `connectors/`, `core/` (no other engine).

- **One take.** The whole script is read in a single `with-timestamps` request and cut into scenes from character timings (halfway through the silence between sentences). Never one request per scene: it restarts the intonation and sounds robotic.
- Intonations (#499): `Scene.delivery` → tag before the sentence in `compose_take`, `voice.direction` repeated after a played scene. Every place composing or comparing a take must pass the deliveries. No delivery = the same text and key as before. A new tag needs the user to listen to it first (`core/delivery.py`).
- Audio tags (`[...]`) are never spoken text: strip them from captions.
- `voice.speed` is applied afterwards with `atempo`, timings scaled (v4 has no speed setting).
- edge-tts is the fallback, scene by scene, with a warning; a fallback voice records no take key.
- Silent corrections (#302, `silent_edits.py`): the take key is computed on `heard_texts(...)`; every place comparing the voice key must use it.
- A voice already paid is kept, even when an option that made it is gone (#452).

**Run files**: `voice.mp3`, `voice/` (`take.json` is the cache), `timeline.json` (source of truth for pictures and captions, `core/timeline.py`).
