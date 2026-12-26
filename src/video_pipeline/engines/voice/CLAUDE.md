# engines/voice/: narration and word timings

**Imports**: `connectors/`, `core/` (no other engine).

- **One take.** The whole script is read in a single `with-timestamps` request and cut into scenes from character timings (halfway through the silence between sentences). Never one request per scene: it restarts the intonation and sounds robotic.
- Intonations (#499): `Scene.delivery` → tag before the sentence in `compose_take`, `voice.direction` repeated after a played scene. Every place composing or comparing a take must pass the deliveries. No delivery = the same text and key as before. A new tag needs the user to listen to it first (`core/delivery.py`).
- Audio tags (`[...]`) are never spoken text: strip them from captions.
- Takes are made at 1; the reading speed is applied afterwards (`pauses.py`, #530). `voice.speed` is only the default of a new video and is in no cache key (`_take_key` writes 1.0; `take_speed` recognises takes paid at another speed).
- edge-tts is the fallback, scene by scene, with a warning; a fallback voice records no take key.
- Silent corrections (#302, `silent_edits.py`): the take key is computed on `heard_texts(...)`; every place comparing the voice key must use it.
- A voice already paid is kept, even when an option that made it is gone (#452).

**Run files**: `voice.mp3`, `voice/` (`take.json` is the cache), `timeline.json` (source of truth for pictures and captions, `core/timeline.py`).

## Reading speed and pauses (#530, #498, `pauses.py`)

- `voice.mp3` and `timeline.json` are rebuilt from `voice/base.mp3` (the voice as made) and `voice/base.json`; never pad what is already padded. `take.*` is never touched.
- Speed: `atempo` on `base.mp3`, timings divided, then each silence between scenes completed up to the longer of the pause wanted and the original silence: speeding up never shortens it. `AssemblyOptions.speed` applies on top of the speed the voice was made at, never past 1.2 in all.
- A silence is completed up to the target, inside a real silence of the sound: never at the scene boundary of the timeline (it can fall on the next word). No silence found: nothing added, logged.
- `SceneTiming.pause` belongs to the scene that ends. Anything paid (clip, sound) is sized with `spoken_duration`.
- The take key and the « Voix » fingerprint do not change; the edit fingerprint does (`AssemblyOptions.pauses`, absent = none).
