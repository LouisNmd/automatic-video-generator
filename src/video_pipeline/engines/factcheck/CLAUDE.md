# engines/factcheck/: every claim is checked before the voice

**Imports**: `connectors/`, `core/` (no other engine).

- `fact_checker.py`: Claude with web search, then structured output (two calls: citations and structured outputs do not mix). Web searches are billed; `factcheck.max_searches` caps them.
- A claim judged false blocks the run before the voice (`factcheck.block_on_false`).
- **Partial recheck**: `FactCheckReport.scene_hashes` (text + claims per scene). Only changed scenes are sent, other verdicts are kept, sources merged without duplicate URL, the person's acceptance removed, and nothing is called if nothing changed. A report without hashes is redone in full. `regenerate factcheck` always checks everything.
- Cost estimates follow the share of scenes to check (`workflow/planning.py`).
- A failure must never mark a claim confirmed.
- **Chosen hook (#465)**: `adopt_hook` carries verdicts over to scene 0 without any call, only for scenes that matched the report before the choice. Louis's own sentence gets `unverified` with `OWN_WORDS`, without `accepted_by_user`.

**Run files**: `factcheck.json`, `factcheck.md`.
