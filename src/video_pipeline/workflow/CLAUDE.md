# workflow/: the steps of a video, validation, cost plans

**Imports**: `engines/`, `connectors/`, `core/`; never `app/`. The CLI and the app both go through here; a route writes into a run through `workflow/` or an engine, under `run.lock`.

```
script → factcheck → hook → voice → mood → cast → keyframes → [human review] → clips → assemble → publish (by hand)
```

## Resume and cache
- `pipeline.py`: each step reuses its outputs when its inputs did not change. Keys: voice take = text + voice id + every voice setting (compared on `silent_edits.heard_texts`); key frame = prompt + model + references; clip = model + provider settings + motion prompt + key frame. `resume` redoes only what changed; `regenerate STEP --scene N` forces.
- `planning.py`: what a command would redo and its cost, **without calling or writing anything**, with the same cache rules as the steps. Every paid confirmation uses it.
- **Clips are paid**: only after the human check (`animate`, `assemble`, `regenerate clips`), never by `generate` or `resume`.
- **Fact-check blocks** before the voice when a claim is judged false (`factcheck.block_on_false`).

## Validation by stage (`validation.py`)
- `--until STAGE` stops after a stage and changes no cache key. A validation stores the stage fingerprint and those of its dependencies (`DEPENDS`); `stale` only if its own files changed or the cache rules would redo it: revalidating without a change never invalidates another. `validate` takes `run.lock`. A run without validations is « nothing validated » (no migration).
- The CLI does not enforce the order (agents, tests); the API does (409 while an earlier stage is not validated; a paid stage answers 409 + plan **before validating anything**).
- `MANUAL_START` = `hook`, `clips`, `assemble`: « Valider » never launches them (#157, #292).
- `video-gen validate --force` (CLI only) wins over cache rules while fingerprints are unchanged; false facts still need `--accept-factcheck`; no cache key or cost plan may read `forced`.
- The only automatic revalidations: `script` after a fix from Vérification (only if it was validated; the fact-check then rechecks only changed scenes), and `factcheck` after a hook choice whose claims are all confirmed.
- `mood` (#407) has no task; skipped when characters were drawn before it was first validated. A save touching only title, description, hashtags, setting or palette keeps « Script » validated (`editing.outside_script`).
- `scene_validation.py` (#160): image, animation and montage can be validated scene by scene. It is only a mark for the person (#481): no stage, price or gate reads it.
- `validation.holds_back` / `blocker` are the one rule of the order: `keyframes` and `clips` never hold back (they say complete or not); the assembly needs a picture for every scene (`readiness.py`). The app assembles with `assemble --existing`, which calls nothing paid.
- Removed options still count in old fingerprints (`fingerprints.py`: `_LEGACY_SOUND_*`, `_legacy_title`): keep them.

## All in one (`auto.py`, `auto_facts.py`, `auto_state.py`, #527)
- `video-gen auto RUN` / `generate … --auto` only chain the existing steps, in one process under one `run.lock`. A stage already validated (or skipped) is left alone; each stage passed is recorded with `Validation.auto`, which lets the next one start and stays « non relu » until « Valider » replaces it.
- One retry per step; none for a missing key or a refused account. The keys of the stages still to make are checked before anything is paid. No clip, no publication.
- A false claim: rewrite (instruction built by the code), free script checks, coherence check (`engines/script/coherence.py`), then a new search. The script is only written once coherent; still incoherent after a second rewrite, or still false after the search: stop before the voice. Louis's own hook sentence is never rewritten.
- A hook whose facts are not sound is reverted and the script's own hook kept. A drawing refused by the check is kept and listed.
- `auto.json` (written as it goes): state, step, quote, real cost since the first start, `over_budget` (never stops), « à revoir » list, stop reason. Running again pays nothing already done. `planning.plan_auto` gives the quote; its high bound holds two rewrites.

## Editing (`editing.py`, `hook_choice.py`)
- The app edits only: title, description, hashtags, setting, palette; a scene's text, claims (0-5, 300 characters), key word (≤ 3 words, in the text), shot and image/motion prompts; a character's look. Scenes are added, removed or moved only through `engines/script/scene_structure.py`, while nothing is attached to a scene position.
- Accepting an image idea (`shot_review`) is the only app edit of a scene's `staging` as a whole. The app never edits `essentials`.
- First save keeps `script.original.json` (written once). Atomic write under `run.lock`.
- Choosing the scenes to animate is free. The engine's rule stays `selected: None` = every scene; only the app writes `selected: []` when images are validated, and never over a choice already made. Zero scenes is a valid choice (still images).
- The app shows `keyframes` and `clips` as one stage, « Scènes » (`validation.for_screen` words the messages); engine and CLI keep two.
- A hook choice writes scene 1 and `hook`, refuses an essential edit not accepted, keeps `hook_before.json` to revert.

`review.py` serves the CLI checklist only; `quality.py` gathers existing warnings (`watch` / `blocking`), adds no rule and never blocks a validation.

**Run files written here**: `manifest.json`, `script.original.json`, `hook_choice.json`, `hook_before.json`, `auto.json`.

## Video to reassemble (`assembled.py`, #230, #504)

`edit_fingerprint` covers the edit choices only; `manifest.json` > `assembled` records the picture of each scene and the voice (without pauses) at assembly. It only words a hint on the page: it invalidates nothing and joins no stage fingerprint. No engine version in it: an app update is not a changed picture.
