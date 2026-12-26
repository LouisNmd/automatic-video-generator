# core/: shared types, files, settings

**Imports**: nothing above `core/`. Pure data and helpers: no service, no engine, and never NumPy or OpenCV at import time.

## Settings and paths (`config.py`)
- **Resources** shipped with the code (prompts, fonts, default `config/settings.yaml`) through `resource_path()`; **data** (runs, logs, music, the user's `.env` / `settings.yaml`) through `data_path()` (`VIDEO_GEN_DATA`, else `VIDEO_GEN_ROOT`, else the repository root). Computed on call, never at import.
- **App mode** (`VIDEO_GEN_APP=1`, frozen app or `--settings-json`): settings from a JSON file only, API keys from the process environment only; `.env` and `settings.yaml` are never read. `SECRET_FIELDS` are never read from nor written to a settings file.
- `STATE_FIELDS` / `Settings.state_view()` is the closed list that stage states may depend on (#313): never a key, never an environment switch, so the app and the CLI agree. In the CLI, the app's `settings.json` wins for those fields.
- **Prices live in `config/settings.yaml` (`pricing`)**. No API returns a price: copy it from the provider's page with the date read, never estimate one.
- A run may have its own duration: `run_state.effective_duration` / `run_settings` is the only place that decides it, and every check uses it. Bounds: `config.check_duration`.

## Binaries, locks, events, costs
- `tools.py` is the only place that knows where `ffmpeg` / `ffprobe` are: never call them by name (an app opened from the Finder has no terminal `PATH`).
- `run_lock.py`: `run.lock` (non-blocking `flock`), taken by every command that changes a run; a second one fails at once.
- `events.py`: no effect without a listener. `phase` is a stable id the front maps to its list; the front never shows a percentage, only a count read from the detail or the elapsed time.
- `costs.py`: one `CostEntry` per billable call, in `<run>/costs.jsonl` (outside a run: `<data>/costs.jsonl`), from the quantity **billed as reported** × `pricing`. Every new paid call records here. Recording never fails a step and changes no cache key. Free reads (balances) are never recorded.

## Rules applied to scripts
- `script_models.py`, `script_rules.py`, `rhythm.py`: the rules of a script **written by Claude** (`require_motion=True`) are never applied to a hand edit; an old script loads without the new fields. Honesty rules (#100): no « partie 2 » / « à suivre ».
- `script_models.hook_sentence` gives the hook shown; numbers, `M.`, `Mme`, `St.` do not end a sentence. `first_sentence` keeps counting the word rules.
- `staging.py` picks the 2D plan from `scene.staging` (never more than 2 alike in a row, never two whole pictures in a row). It is recomputed, never written into `script.json`; an unknown stored plan reads as automatic, nothing rewritten, deleted or paid.
- `redact.py`: every text that leaves the machine (bug report, task log) goes through it, on the final text.

The angle given with a topic (`RunState.brief`) is at most 1000 characters; the run folder is named from the topic only.

## Files of a run
`run_state.py` (`manifest.json`, `STAGES`, file names), `segments/previews.json` and `tasks.jsonl`. Writes are atomic (`files.py`). `french_texts.py` keeps the French of English fields beside the run, in no cache key. Cache keys and fingerprints go through `hashing.py`: changing one redoes (and may re-bill) existing videos.

## « Schéma animé » (#510)
`diagram_plan.py`: one sheet per scene and the boxes read on the drawings (two files in the run's diagram folder); `FIGURES` is the one table the checks, the prompt and the screen read. `diagram_check.py`: refusals in French; a renderer only draws what `usable` returns, so a wrong sheet never blocks an edit. A plan pins the scenes to their position.
