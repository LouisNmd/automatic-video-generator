# Agent instructions: automatic-video-generator

You are working on **automatic-video-generator**, a personal Python pipeline that turns a topic into a short vertical video (TikTok, YouTube Shorts, Instagram Reels) about surprising historical facts, narrated in **French**. Read this file entirely before acting, then `agent.md` (architecture, in French) and `README.md` (usage). When they disagree with the code, the code wins: fix the doc in the same change.

## 1. Who you work for

- A single user, Louis, who uses this tool **personally**, for about 2-3 videos a week. He is French: **answer him in French**, keep code, identifiers, commit messages and docstrings in English, and write every user-facing string (CLI output, log messages, errors, generated content, README) in French.
- He asked for this explicitly: **ask questions rather than assume** ("n'assume rien"). Ask before any expensive or hard-to-reverse choice (a new paid service, a new external dependency, a schema change, deleting a feature). For small, reversible decisions, decide, then say what you decided.
- Budget: **about 50 €/month for every paid service together** (Claude API, ElevenLabs, Gemini…). Estimate the per-video cost of anything you add and mention it.
- His machine: **an Intel Mac (x86_64)**, Python 3.15 from python.org, **no Homebrew** (Homebrew no longer supports Intel Macs). FFmpeg and ffprobe are static binaries placed next to the `video-gen` command. Any install instruction you give must work in that setup; never assume `brew`.
- Publication to platforms happens **only after his explicit validation**. Never publish, post, or upload anything on your own.

## 2. Product goals (what "good" means)

1. **Hold attention**: viral short-form pacing. Hook of 12 words max in the first 3 seconds, one short sentence (≤ 18 words) per scene, a new image every ~3-4 s, 35-50 s total, a punchline that echoes the hook. These rules live in `prompts/script_system.txt`, `config/settings.yaml` (`project.*`) and `validate_script` (`script_models.py`).
2. **Images must show what the voice says, at that moment.** Real archive images first; stock photos were removed on purpose (they caused the mismatch).
3. **A natural, human voice**: native French voice, Eleven v4, the whole script read in one take.
4. **Facts must be true**: every factual claim is checked with web search before voicing; a false claim blocks the run.
5. **Legal reuse only**: public domain, CC0, CC BY, CC BY-SA, or "no known restrictions" (Library of Congress). Credits for CC BY/BY-SA go into the post caption. Generated images are labelled visibly and disclosed in the caption.

## 3. Pipeline and code map

```
topic → script (Claude, structured output) → factcheck (Claude + web search)
      → voice (ElevenLabs single take, timings) → visuals (archives judged by Claude)
      → captions (ASS from word timings) → [human review] → assemble (FFmpeg)
      → [human confirmation] → publish (YouTube / TikTok draft / Instagram)
```

`src/video_pipeline/`:
- `main.py`: CLI `video-gen` with the commands `generate`, `resume`, `regenerate`, `pick`, `assemble`, `publish`, `auth`, `status`, `voices`, `suggest` (+ `check` once PR #14 is merged).
- `config.py`: `Settings` (Pydantic) = `config/settings.yaml` + `.env`. Secrets come only from environment variables. `PROJECT_ROOT`, `project_path()`.
- `llm.py`: the single Claude client. `parse()` = structured outputs (`messages.parse`, text or image blocks); `research()` = web search tool.
- `script_models.py`: `Script`, `Scene` (`text`, `visual: VisualPlan`, `claims`), `validate_script`. `visual_plan()` upgrades old scripts (`visual_query` / `archive_query`).
- `script_generator.py`, `theme_suggester.py`, `fact_checker.py`.
- `voice_generator.py`: ElevenLabs single take (`compose_take`, `split_take`, cache `voice/take.json`), edge-tts fallback scene by scene. `voices.py`: search, add and test voices from the ElevenLabs Voice Library.
- `timeline.py`: real timings of scenes and words (the source of truth for images and captions).
- `visuals/`: `providers.py` (Wikipedia, Commons, LoC, Europeana, Met, Smithsonian + licence filtering), `judge.py` (Claude Haiku scores the thumbnails), `ai_image.py` (Gemini, last resort), `images.py` (download, thumbnails, crops, label, via ffmpeg), `contact_sheet.py`, `__init__.py` (`VisualsFetcher`: orchestration, deduplication, credits, `pick`).
- `captions.py` (kinetic ASS), `assembler.py` (FFmpeg: Ken Burns, blurred background for landscape images, burnt-in captions, music).
- `pipeline.py` (resumable steps), `run_state.py` (`manifest.json`, step names and file names of a run).
- `publishing/`: `base.py` (`PostContent`, caption), `youtube.py`, `tiktok.py`, `instagram.py`.

A run lives in `output/<timestamp>_<slug>/` with fixed names: `manifest.json`, `script.json`, `factcheck.json/.md`, `voice.mp3`, `voice/`, `timeline.json`, `visuals/` (images, `index.json`, `contact_sheet.html`, `candidates/`), `credits.txt`, `captions.ass`, `final.mp4`. Never store absolute paths in a run.

## 4. Invariants: do not break these

- **Resumable, minimal recomputation.** Each step reuses its outputs when its inputs did not change (cache keys: the voice take = text + voice id + every voice setting; visuals = the scene's `visual` plan). `resume` redoes only what changed; `regenerate STEP --scene N` forces a step. If you add a setting that changes an output, add it to that output's cache key.
- **Files the user edits by hand win**: an image he drops in `visuals/scene_03.jpg`, or his edits to `script.json`, are never overwritten silently.
- **Voice = one take.** ElevenLabs reads the whole script in a single `with-timestamps` request; scenes are cut from the character timings (cut halfway through the silence between sentences). Do not go back to one request per scene (it restarts the intonation and sounds robotic). Audio tags (`[...]`) are never spoken text: strip them from captions.
- **Eleven v4 has no speed or style setting.** `voice.speed` is applied afterwards with ffmpeg `atempo`, and the timings are scaled. `language_code` is sent for every model except `eleven_multilingual_v2`; the direction tag only to v3/v4.
- **Visuals order**: relevant archive (judge score ≥ `visuals.min_score`) → a nearby scene's image cropped differently → Gemini image with a visible label → best archive flagged "peu pertinente". Never the same archive image for two scenes. No stock photos.
- **Licences**: keep the filters in `providers.py` strict. **Gallica / BnF is excluded**: it requires a paid licence for any commercial use, monetised videos included (also excluded from Europeana by default).
- **Fact-check blocks** before the voice is generated when a claim is judged false (`factcheck.block_on_false`).
- **Human gates**: the run stops for review before `assemble`, and `publish` asks for confirmation. YouTube uploads from an unaudited API project are forced to private; TikTok uploads go to the drafts.

## 5. External services: known facts and traps

- **Claude**: `claude-sonnet-5-5` (scripts, fact-check), `claude-haiku-5-5` (theme suggestions, image judging). Claude 5.x models **reject `temperature` and `top_p` (400 error)**. Use structured outputs (`LLMClient.parse`) rather than parsing JSON by hand. Structured outputs are incompatible with citations, so the fact-check makes 2 calls. Web search costs $10 per 1,000 searches (`factcheck.max_searches`). Claude is the only LLM provider: do not add another one without asking.
- **ElevenLabs**: default model `eleven_v4` (released 2026-09-28; ~$0.08 per 1,000 characters on the API). The default voice `pNInz6obpgDQGcFmaJgB` ("Adam") is American and sounds flat in French: point the user to `video-gen voices`. Using v4 on `/with-timestamps` is confirmed by public integrations, not by the official docs: if it fails, the pipeline falls back to edge-tts with a warning and `eleven_multilingual_v2` is the way back.
- **Image sources**: Wikipedia, Commons, Library of Congress and the Met need no key; Europeana (`EUROPEANA_API_KEY`) and Smithsonian (`SMITHSONIAN_API_KEY`) are free. The Met moved to a paginated search API, `v1.1`, in October 2026: its response format is the least verified part. **Pexels stopped issuing API keys; Pixabay was removed on purpose.**
- **Gemini** (`GEMINI_API_KEY`, `gemini-3.1-flash-image`, ~$0.07 per image): only for the last-resort image, never to replace archives.
- **MAGI-2 clips** ($0.08 per second): `clips.provider` = `wavespeed` (default, `WAVESPEED_API_KEY`; a key only works after a first top-up; key frame uploaded through `media/uploads`, then sent as an `image` URL) or `sandai` (`SAND_API_KEY`; Sand AI did not sell credits yet in December 2026). Task creation is billed and never resent automatically except after a 429; a pending task is only resumed with the provider that created it.
- **Python packages**: `cryptography` ships no Intel-Mac wheel since 49.0: it is pinned `<49` on darwin/x86_64 in `pyproject.toml`. Before adding a dependency with compiled code, check that it publishes a wheel for macOS x86_64 and CPython 3.15 (or abi3); pip cannot compile it on the user's Mac.
- **FFmpeg** must have libass (captions). `ffprobe` is required as well.

## 6. How to work

- **Setup**: `pip install -e ".[dev]"`. Checks to run before every commit, all of which must pass: `ruff check .`, `ruff format --check .`, `mypy` (strict), `pytest -q`. CI runs the same on Ubuntu with Python 3.12 and ffmpeg.
- **Tests never use the network** or real API keys: fake the providers, the judge, the LLM, ElevenLabs and Gemini with monkeypatch (see `tests/test_visuals.py`, `tests/test_voice.py`). Tests marked `requires_ffmpeg` run real ffmpeg on generated tones and colour images (`tests/conftest.py`). Every behaviour change comes with a test.
- **Style**: type hints everywhere, Google-style docstrings that explain *why*, `loguru` for logs, `tenacity` for retries on network calls, explicit errors with a French message that tells the user what to do next. All configuration goes through `settings.yaml` / `.env`, with commented defaults in `config/settings.yaml` and `.env.example`.
- **Git**: never commit to `main`. **One branch and one PR per improvement area**, with a French title and description that say why, what changed, what was verified, and what could not be verified. Do not force-push: merge `main` into the branch if needed. If `gh pr create` fails, create the PR with `gh api repos/LouisNmd/automatic-video-generator/pulls`. Merging is the user's decision (he squash-merges).
- **Docs**: update `README.md`, `agent.md`, `.env.example` and `config/settings.yaml` in the same PR as the code.
- **Verify, and be honest about limits.** When you cannot reach an API (sandbox, no key), say so in the PR and in your answer, and name what the first real run must check. Do not present simulated tests as proof that an external API works.
- **Look things up**: anything about a current API, model, price or licence must be checked in the provider's documentation before you rely on it; the ecosystem moves fast (models released, APIs retired, key issuance paused).

## 7. Current state (December 2026)

- Merged in `main`: bug fixes and the Claude switch, resumable steps, the fact-check, the publishing module, fast pacing, archive visuals with Claude judging and the contact sheet, the Intel-Mac `cryptography` pin, natural voice (Eleven v4, single take, `voices` command).
- Open: **PR #14** (`fix/env-loading`): `.env` is looked for in the project root, then in the current folder and its parents; an empty exported variable no longer hides a `.env` value; adds `video-gen check` (keys found, look-alike files, FFmpeg/libass).
- **The full pipeline has not yet been run end to end with real keys.** The first real runs will surface integration issues (ElevenLabs v4 timings, the archive APIs' real responses, Gemini). Treat the user's logs as the main source of truth and fix from them.
