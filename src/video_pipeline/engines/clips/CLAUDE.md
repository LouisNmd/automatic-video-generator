# engines/clips/: paid AI clips from key frames

**Imports**: `connectors/`, `core/`, `engines/images`.

- **Paid and after the human check only.** A scene outside the selection (`clips/index.json` > `selected`, None = all) is a still; its clip on disk is never deleted.
- `core/clip_models.py` is the only place for a model's endpoint, durations, options and price; a price is copied from the provider's page with `pricing_source` and `pricing_date`, never estimated.
- **Never create a task twice**: its id is saved before waiting; a pending task is resumed only with the provider and model that created it, otherwise it stays blocked.
- The cache key includes the model id, the base (motion prompt + key frame) does not: switching model reuses a clip without paying. Another model only when asked (`regenerate clips --model`).
- A chosen duration or model per scene is kept until `regenerate clips --scene N`.
- A clip dropped by hand wins.
- `clip_motion.py` (#110): a still hook is warned about, never blocking.

**Run files**: `clips/scene_NN.mp4`, `clips/index.json`.
