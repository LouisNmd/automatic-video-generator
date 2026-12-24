# engines/sound/: music and ambience

**Imports**: `connectors/`, `core/` (no other engine).

- **No automatic sounds** (#285, Louis, 17 December 2026): no whoosh, impact, opening sound nor riser, no shipped sound file. Do not bring them back.
- Catalogue music is **CC0 and instrumental only** (`assets/music/catalog.json`: `vocals` required, `true` refused); `scripts/prepare_music.py` needs the licence and vocals checked by hand.
- `user_folders.py` (#150) is the only access to the user's music folder: never raises, never required to exist. Ids `user:<name>` are compared with the listing, never joined to a path; never write folder paths into a run.
- `music_generator.py` (#153): always instrumental; a billed call is never resent; files are moved to `_retirées/`, never deleted.
- `ambience.py` (#276): one sound per scene, **never paid twice** (same key = no call, an archived file is brought back; only « Régénérer » draws again). Without a sound, the FFmpeg command and every fingerprint stay unchanged: keep it so.
- A failed loudness measure = gain 0 and a warning.

**Run files**: `ambiance/index.json`, `assembly.json` keeps `user:<name>` only.
