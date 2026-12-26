# engines/hook/: find and rank hooks

**Imports**: `connectors/`, `core/`, `engines/script`, `engines/factcheck`; no picture or sound engine. `video-gen hook RUN [--plan]`, paid (target ≤ 0.30 $, step `hook`, settings `hook.*`).

- Rules of a good hook: `prompts/hook_rules.txt`, shared with the script prompt: 12 words at most, the strongest fact, the outcome may be said but not the explanation, statement or question with no quota.
- Hooks are built **from the story only**; the fact-check excludes, it supplies no material. Offline fidelity check (cited passage, numbers, names).
- Order: candidates → free filters → a separate editor who drops and rewrites (a rewrite passes the filters again) → viewer judge (sees only sentence and image) → author check → pairwise ranking in both orders → 3 finalists.
- **Never modifies `script.json`**; `weak_subject` or an error is a warning, never a block.
- **Louis's judged sentences never enter a prompt** (they live in `tests/fixtures/hook_judgements.json`; the calibration command was removed once the prompt was settled).

- **Choosing costs nothing** (`workflow/hook_choice.py`): a finalist takes over the verdicts of the report the search read; else, and only then, a paid check of the changed scenes is offered. A new choice and « revenir » start from `hook_before.json` + `hook_before_check.json` while the script was not changed since.
- **Calls of one judging step leave together** (#526, `waves.py`, 8 at once). Threads only make the call; verdicts, points and warnings are written by the main thread in the order of the candidates. One progress bar (`fraction`); the log gives the time, calls and output tokens of each step. Do not lower the thinking level without Louis: compare the finalists on the same candidates first.

**Run files**: `hook.json` (every keep and refusal explained), `hook_history.json`.
