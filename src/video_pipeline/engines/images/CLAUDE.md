# engines/images/: characters, key frames, 2D drawings, archive pictures

**Imports**: `connectors/`, `core/`, `engines/motion2d`; never `montage` nor `publishing`.

## Style and consistency
One hand-drawn 2D cartoon style (`visuals.style`). The cast is drawn first; a key frame is drawn with the references of its characters; a missing reference blocks that scene with a French message, never a silent fallback. Places are consistent only through words. No stock photos.

## First image (#467)
`first_image.py` writes the plan of scene 1 with its own prompt; `workflow/first_image.py` decides when (first drawing, or a redraw asked for), never over what the person owns (in doubt, do not replace), never at the price of redrawing another scene, and a failure draws the current plan. `first_image.json` is in no fingerprint. Judged images stay in `tests/fixtures/first_image_judgements.json`, never in a prompt.

## Never lose an image
`origin.py` is the one answer to where an image comes from (generated, dropped, restored, archive, #507); in doubt it is the person's. A dropped image always wins and is never overwritten. Any code that replaces an image file calls `visuals/history.archive()` first (`visuals/_remplacées/`): **never `unlink` a generated or dropped image**. `restore()` is free and marks it « manuel ». No automatic cleanup or size limit (ask Louis first); the only deletion is `history.clear()`, confirmed, limited to listed files.

## Prompts (`visuals/prompts.py`, `layers/prompts.py`)
- A scene's `image_prompt` replaces only the scene part, never the common part (#293). `image_texts.drawing` is the one list of texts sent for a drawing: add any new prompt text there.
- Portrait and anatomy rules (#268, #274) are appended by `ai_image` when sending to Gemini, for every drawing: never in a stored prompt nor a cache key.
- `image_rewriter.py` and `shot_review.py` only propose; nothing is drawn or applied without a click. Rules of strong images: `prompts/image_rules.txt`. Judged images stay in `scripts/eval_images.py`.

## Layer drawings (`layers/`, 2D engine)
One whole 9:16 picture per scene, never shared nor cut out. **One scene, one image** (#475): the drawing is `visuals/scene_NN.*` (the entry's `file` is `../scene_NN.*`); `layers/` only describes it. A scene that has an image is never drawn again for another plan type or mode: `sync_scene` takes it. Marks and zones belong to one picture (`swap_marks`). A video made before keeps two files until the person acts on the scene (`scene_files.merge_scene`, under the run lock, nothing deleted); screens and the cover ask `core/scene_picture.shown_image`, fingerprints keep the file in place. Key = prompt + model + references; **one call per drawing** (#275). A refused check is an opinion, not a lock (#257): the drawing stays, is listed « à vérifier », journaled, blocks nothing. `keep` and `recheck` are free and **never call Gemini**; `kept` and dropped drawings are never redrawn. Circuit breaker: `MAX_FINAL_FAILURES` technical failures.
A mark placed by hand is never recalculated over. A scene resolved as 2D gets no key frame unless forced (#271). A dropped or restored image is the drawing: it is animated. « Dessins à vérifier » lists only what the current plan needs (#297).

## Archives (`archive/`, #305)
Wikimedia Commons, chosen by hand, licence filtered by code, never animated nor drawn over, records tied to the file content.

**Run files**: `visuals/cast/<id>.png`, `visuals/scene_NN.png`, `visuals/index.json`, `visuals/layers/` (`index.json`, `refusals.jsonl`), `visuals/history.json`, `visuals/_remplacées/`, `visuals/archive.json`, `shot_review.json`, `image_rewrite.json`, `first_image.json`.
