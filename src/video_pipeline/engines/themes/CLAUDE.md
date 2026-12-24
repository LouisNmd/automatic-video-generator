# engines/themes/: theme suggestions

**Imports**: `connectors/`, `core/`, `engines/script`; no picture or sound engine.

- `theme_suggester.py` (#438): two calls at most (a writer asked for a few extra themes, then a cold reader), free filters and no repeat of a story already made. Model: `llm.suggest_model`. Confirmed before paying.
- Themes are **unverified**: the fact-check comes later. The video keeps `title`, `angle`, `context`, `emotion`.
- Never manufactured anger, never a news subject treated to outrage (#114).
- Prompts: `prompts/theme_system.txt`, `theme_reader_system.txt`. Titles Louis judged stay in `scripts/eval_themes.py`, never in a prompt.

**Files**: `output/themes.json` (last list).
