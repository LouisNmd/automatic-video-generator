# app/: local server, window, CLI

**Imports**: every lower layer; nothing imports `app/` but `main.py` and `worker.py`. The server **never loads NumPy or OpenCV**: heavy work runs in a `video-gen worker` subprocess (`jobs.py`: one per task, at most one per run).

## Server security
Token on every request (except `/api/health`), local `Host` only, cross-origin changes refused, no CORS. Run files are served only from inside their run folder. `POST /api/open-url` opens only the upload pages and recorded links; `/reveal` only files of the run.

## Keys and settings
- The app never reads `.env` nor `settings.yaml`. Keys are in **one** macOS keychain entry (`keys.py`, #419), read once per launch, written through the spare `secrets.next`; a failed reading is never « no key »; old per-key entries are removed only by a later version already started. Keys reach the worker by environment only; never in a file, an argument, a log, an event or a response (only « set: yes/no »).
- `store.py`: `~/Library/Application Support/Video Generator/` (`VIDEO_GEN_APP_SUPPORT` in tests). `settings_form.py`: the form comes from the schema; a new setting needs a French label there.

## API rules (`routes/`, one file per domain, registered in a frozen order)
- A paid action answers 409 with its plan until `confirmed`; a model whose key is missing is refused (422) before that. A balance warning never blocks.
- The picked clip model is never stored unless « Utiliser ce modèle par défaut ».
- The front shows what the server says and computes nothing (stale stages, « Réassembler », previews).
- « Tout faire d'une traite » (#528): one confirmation (`POST …/auto`, or `all_in_one` on a new video), then the `auto` command in the worker. `auto_view.py` writes every sentence, amount and « À revoir » line from `auto.json`; a stage done by the chain keeps `auto` until the person validates it.
- A change of the API: `npm run gen:openapi && npm run gen:types`.
- A new run file that a screen shows goes into `run_detail.WATCHED`, else the page does not refresh (#464).
- `run_detail.py` is tolerant: a missing or broken file is an explicit state, never a 500.

## Publication (assisted and manual, #121)
The app prepares texts (warnings never block), opens the upload page, reveals the file, records « Marquer comme publiée ». **No upload API, no OAuth, no platform key**: do not reintroduce one without asking. `clipboard.py` sends to `pbcopy` through stdin with a UTF-8 locale and never logs the text.

## Self update (#366) and packaging
- `updates.py`, `self_update.py`, `swap.sh`, `routes/update.py`: only on a click, automatic rollback. Never add a way to redirect the published app away from GitHub, never `xattr -d` the quarantine. A change there is checked by a `release.yml` rehearsal (which runs the update test).
- `packaging/`: PyInstaller spec, smoke test. `release.yml` builds on `macos-15-intel`; rehearsal = box « Publier » unticked.
- Parallax models are downloaded only after a click (HTTPS, GitHub, SHA-256), into `Application Support/Video Generator/modeles`; never in git nor in the app.
- `redact.redact` covers everything added to the bug report.
- Not verified from an agent: keychain, WebKit playback, `pbcopy`/Finder helpers, the packaged app on the Mac.

**CLI** (`cli/`): `run_command()` returns data, shared with the worker; one JSON line per event, final `result` or `error`.
