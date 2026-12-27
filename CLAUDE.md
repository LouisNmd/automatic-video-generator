# Agent instructions: automatic-video-generator

A personal Python pipeline and Mac app that turns a topic into a short vertical video (TikTok, YouTube Shorts, Instagram Reels) about surprising historical facts, narrated in **French**. This file holds what applies to **every** ticket. Then read the guide of each folder you touch (§3), `agent.md` (architecture, in French) and `README.md` (usage). When a doc and the code disagree, the code wins: fix the doc in the same change. If the intent is unclear, ask Louis.

## 1. Who you work for

- A single user, Louis, who uses this tool **personally**, about 2-3 videos a week. He is French: **answer him in French**; code, identifiers, commit messages and docstrings are in English; every user-facing string (app screens, CLI output, log messages, errors, generated content, README) is in French.
- **Ask questions rather than assume** (« n'assume rien »). Ask before any expensive or hard-to-reverse choice (new paid service, new external dependency, schema change, deleting a feature). Decide small reversible things yourself, then say what you decided.
- Budget: **about 50 €/month for every paid service together**. Estimate the per-video cost of anything you add and say it.
- He uses the **Mac app** (`Video Generator.app`), not a terminal. The CLI (`video-gen`) is the development and agent tool.
- **Publication happens only after his explicit validation, by hand.** Never publish, post or upload anything.

### His machine

- **MacBook Air 2017: Intel x86_64, 8 GB of RAM, integrated graphics, macOS 15** (15 December 2026). Apple's last official macOS for it is 12.7.6, so macOS 15 is an **unofficial install**: when something fails only on his Mac (WebKit, graphics, a system update), consider that cause and say so instead of guessing.
- **Floor: macOS 15** (Louis, 15 December 2026, #177; OpenCV 5.1 imposes it): `LSMinimumSystemVersion` 15.0 in `packaging/video_generator.spec`, and `packaging/smoke_test.py` fails if a bundled binary needs newer. **The front still targets Safari 15** (see `frontend/CLAUDE.md`): do not use a newer web API.
- **No local LLM, no PyTorch, no ONNX Runtime** (no current Intel-Mac builds). A **small image model** read by `cv2.dnn` on his Mac is allowed (Louis, 23 December 2026, #422). Anything heavy (render, parallax, a model) is **measured on this Mac** before it is called fine; never size memory or time on a bigger machine.
- Python 3.15 from python.org, **no Homebrew**: never write `brew` in an instruction. FFmpeg (with libass) and ffprobe are static binaries (https://evermeet.cx/ffmpeg/), next to `video-gen` or bundled in the app.
- A dependency with compiled code must publish a wheel for macOS x86_64 and CPython 3.15 (or abi3): pip cannot compile on his Mac. `cryptography` 49+ ships no Intel-Mac wheel: pin `<49` if a dependency ever needs it.

## 2. Product goals (what « good » means)

1. **Hold attention**: short-form pacing. Hook of 12 words at most in the first 3 seconds, one short sentence (≤ 18 words) per scene, a new shot every 3-4 s, reached by a camera movement in one continuous video (no cut), 35-50 s in total, a 5-beat story starting on the strangest image, four ideas after the hook (something new, a belief challenged, a true deadline, the proof before the last sentence: `plan`), natural idiomatic French, an attention relance every 3-4 scenes (truthful connectors only: « Pourtant » must oppose something said before), one open loop just before the turn, a punchline that echoes the hook, at most 3 key words per video. Where they live: `prompts/script_system.txt`, `config/settings.yaml` (`project.*`), `validate_script`.
2. **Duration is a default; a video may have its own** (20-90 s, at most 40 s between min and max). The scene count follows it (a scene is 3-4 s), and the app says when the subject does not fit.
3. **Understood on first listen** (wins over pacing on conflict): every person, place and link is introduced before it is used, no unexplained word, 4-7 `essentials` the viewer must get.
4. **Images show what the voice says, at that moment.** A **hand-drawn 2D cartoon**, one style for every video, the same characters in every shot; real figures are stylised cartoon versions. No stock photos. A scene may show one real archive picture from Wikimedia Commons, chosen by hand, never automatic (Louis, 21 December 2026, #305).
5. **A natural, human voice**: native French voice, the whole script read in one take.
6. **Facts are true**: every factual claim is checked with web search before voicing; a claim judged false blocks the run. One exception, decided by Louis (#465): a hook sentence he wrote himself is kept as « non vérifiée », never « confirmé ».
7. **Disclosure**: images and clips are AI-generated; `credits.txt` says so and it goes into the post caption.

**Attention rules need a source** (`docs/attention-sources.md`): each rule about the viewer's attention has a row (evidence A/B/C or « hypothèse »), cited `[Rn]` next to the rule. **No unsourced attention figure in a prompt** (never the « goldfish » myth). A new rule adds its row in the same PR.

**Sentences and images Louis judged never enter a prompt** (they live in `scripts/eval_*.py` and `tests/fixtures/`).

## 3. Code map and dependency rule

```
app/         local server, window, CLI (app/cli/), what the Mac app needs
workflow/    the steps of a video, validation, cost plans
engines/     one folder per job (themes, script, voice, images, motion2d, …)
connectors/  the only code that reaches a service or starts ffmpeg
core/        shared types, files, keys of caches, settings
```

In `src/video_pipeline/` (only `__init__.py`, `main.py` and `worker.py` at the root), a layer imports the ones below, never above, with no cycle; a late import only defers a heavy library and says why (`tests/test_layer_rules.py`). `frontend/` is the React front.

Folder guides (Claude Code loads one when it reads a file of that folder; open it yourself before planning a change):

- `src/video_pipeline/core/CLAUDE.md`, `src/video_pipeline/connectors/CLAUDE.md`, `src/video_pipeline/workflow/CLAUDE.md`, `src/video_pipeline/app/CLAUDE.md`, `frontend/CLAUDE.md`
- `src/video_pipeline/engines/`: `script/CLAUDE.md`, `factcheck/CLAUDE.md`, `hook/CLAUDE.md`, `themes/CLAUDE.md`, `titles/CLAUDE.md`, `voice/CLAUDE.md`, `images/CLAUDE.md`, `motion2d/CLAUDE.md`, `diagram/CLAUDE.md`, `clips/CLAUDE.md`, `sound/CLAUDE.md`, `montage/CLAUDE.md`, `publishing/CLAUDE.md`

A run lives in `<data>/output/<timestamp>_<slug>/`, with fixed file names (`core/run_state.py`). **Never store an absolute path in a run.** A new run file or field must be additive: an old run loads without migration.

## 4. Invariants: do not break these

- **Nothing is paid twice.** A step reuses its outputs when its inputs did not change. A setting that changes an output enters that output's cache key; a change that must not redo existing videos keeps the keys and fingerprints unchanged (`tests/test_frozen_run.py`).
- **Nothing the person made or chose is deleted or overwritten silently**: dropped images, clips, edits of `script.json`. A replaced image or sound is archived, never unlinked.
- **Paid actions are confirmed** with their estimated cost before anything is sent (one exception, asked by Louis: an all-in-one run, `video-gen auto`, has one confirmation for the whole chain, #527); every paid call is recorded in `costs.jsonl`; a billed request is never resent automatically after a response.
- **One command at a time per run** (`run.lock`).
- **API keys are never written** to disk, a command-line argument, a log line or an event, never sent back to the front, never asked for in a conversation.
- **Manual publication**: no upload API, no OAuth, no platform key. Do not reintroduce an upload without asking.
- **Claude is the only LLM provider**: do not add another without asking.
- **Human gates**: the run stops for review before `assemble`; clips are only made after that check. In the app, scenes need no validation to assemble (#481): the person checks the assembled video, which stays to validate before publication. The app's assembly makes no paid call. An all-in-one run records its stages as « automatically, not reviewed » (`auto`), never as validated by the person, and never uses `accept_factcheck`.

## 5. How to work

- **Setup**: `pip install -e ".[dev,app]"`, and `npm ci` in `frontend/`.
- **Checks before every commit**, all passing: `ruff check .`, `ruff format --check .`, `mypy` (strict), `pytest -q -n auto` (quick local loop: add `-m "not slow"`; CI never filters); in `frontend/`: `npm run lint`, `npm run typecheck`, `npm test`, and regenerated API types (`npm run gen:openapi && npm run gen:types`).
- **Tests never use the network or real keys**: fake the services with monkeypatch. `requires_ffmpeg` tests run real ffmpeg on generated media. Every behaviour change comes with a test. A slow test is made cheaper (small 9:16 size such as `270x480`), never deleted, and marked `@pytest.mark.slow` above one second. Tests are independent of order and of each other (no fixed path, port or file name); the fake worker (`tests/fixtures/fake_worker.py`) is slow only on request.
- **Test audit**: `python scripts/mutation_check.py` (slow, never in CI; `docs/audit-tests.md`).
- **Style**: type hints everywhere, Google-style docstrings that explain *why*, `loguru`, `tenacity` for network retries, errors in French that say what to do next. Settings have commented defaults in `config/settings.yaml` and `.env.example`.
- **Git**: never commit to `main` (only the release workflow does). **One branch from `main` and one PR to `main` per improvement**, never stacked on another PR's branch (Louis squash-merges: a stacked PR's changes never reach `main`). French title and description: why, what changed, what was verified, what could not be. Never force-push: merge `main` into the branch. If `gh pr create` fails, use `gh api repos/LouisNmd/automatic-video-generator/pulls`. **Merging is Louis's decision.**
- **Versions**: never bump the version; add entries under « Non publié » in `CHANGELOG.md`. Louis releases with Actions › Release (app Mac), rehearsal first (`scripts/bump_version.py`).
- **Docs**: update `README.md`, `agent.md`, the folder guide, `.env.example` and `config/settings.yaml` in the same PR as the code. `tests/test_docs.py` checks the cited paths and the size of this file.
- **Verify, and be honest about limits.** Say what could not be verified (no key, no Mac) and what the first real run must check. A simulated test is not proof that an external API works.
- **Look things up**: any current API, model, price or licence is checked in the provider's documentation first.

## 6. Current state (December 2026)

- Version **1.9.0** is released as a Mac app; `CHANGELOG.md` says what each version brought and what waits under « Non publié » (the reorganisation of the code, #445 to #451).
- Louis uses the app with real keys: treat his logs and screenshots as the main source of truth and fix from them.
- Nothing can be tried on his Mac or with real keys from an agent's sandbox: say which of the two a change still needs.
