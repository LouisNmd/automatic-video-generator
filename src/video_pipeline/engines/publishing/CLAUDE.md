# engines/publishing/: what Louis copies and uploads himself

**Imports**: `connectors/`, `core/`, `engines/factcheck`, `engines/images`, `engines/titles`, `engines/montage`.

- **No upload**, no platform API (#102, #121): YouTube locks unaudited API uploads to private, TikTok refuses personal-use apps, Instagram needs a professional account. `kit.py`: texts with each platform's limits (dated), upload pages, reminders, `check_link` (https, domain per platform). Warnings never block.
- `sources.py` (#503): only pages `factcheck.json` holds, for confirmed claims of unchanged scenes; dropped before any mention when the text is too long. A publication marked before keeps its texts (`Publication.sources`). Box in `publication.json`.
- `base.py`: captions; hashtags are normalised in `normalize_hashtags` only (#308). The post caption carries the AI disclosure.
- `cover.py` (#118, #424): thumbnail `cover.png` 1080×1920, without OpenCV (the cut-out base is made by the worker in `engines/motion2d/thumbnail.py`). Nothing replaced is deleted; no stage fingerprint depends on it.
- `marks.py`: « Marquer comme publiée », under `run.lock`.

**Run files**: `cover.png`, `cover.json`, `cover/`, publication marks in `manifest.json`.
