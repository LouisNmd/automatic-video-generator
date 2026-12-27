# engines/script/: writing, reviewing and changing the script

**Imports**: `connectors/`, `core/`, `engines/factcheck`; no picture or sound engine.

- `script_generator.py`: Claude writes cast, scenes (beat, shot, claims, `essentials`, `fit` first). The angle given with the topic (`brief`, `Idea`) is an idea to keep, **never a verified fact**.
- `delivery` (#499): proposed in the script call, brought back to the rules by `core/delivery.limit_deliveries`; it never enters `text`. No trial sentence in the prompt.
- `plan` (#502, `core/script_plan.py`): four ideas planned before the scenes; free checks only on a script Claude has just written; in no voice or fact-check fingerprint (their facts are in `claims`); scene numbers follow scene moves like `essentials`.
- `script_style.py` (#369): one extra call on a script just written, never on an existing, edited or rewritten one; offline guards keep the draft if a number, a name or a rule would move. `project.writing_style` is in no fingerprint.
- `script_review.py`: a viewer who knows nothing reads only the spoken texts. **It never blocks nor invalidates**: failure = warning; no automatic rewrite (#299); `review.json` is in no stage fingerprint.
- `script_rewrite.py`: a rewrite is asked and paid; scenes linked by `depends_on` are accepted together; scene 1 stays after a chosen hook unless asked.
- `coherence.py` (#527): one short call asking whether the story still holds after a rewrite made by the all-in-one run; it judges no fact.
- `proofreader.py` (#303): every proposal is filtered; `proofreading.json` is in no fingerprint.
- `scene_structure.py` (#300): add, delete, move scenes only while nothing is attached to a position; verdicts and essentials follow their scene. A script stage with an empty scene cannot be validated.
- `plan_writer.py`, `motion_writer.py`: proposals or missing `shot.motion`; nothing saved unless every scene passes.

**Prompts** (`prompts/script_system.txt`, `hook_rules.txt`, `image_rules.txt`): attention rules cite `[Rn]` of `docs/attention-sources.md` on lines starting with `;;`, stripped before sending. Never add Louis's example sentences. Measure a prompt change with `scripts/eval_scripts.py` (paid, on request).

**Run files**: `script.json`, `script.draft.json`, `review.json`, `rewrite.json`, `proofreading.json`.
