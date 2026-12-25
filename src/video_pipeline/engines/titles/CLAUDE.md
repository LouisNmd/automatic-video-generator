# engines/titles/: « YouTube title + thumbnail text » pairs

**Imports**: `connectors/`, `core/`, `engines/hook`, `engines/factcheck`; no picture or sound engine.

- `title_engine.py` (#425): three grouped calls (writer, cold reader who sees only the pairs, author with story and facts) around free filters; 3 different angles. A failed call writes nothing. Under 0.10 $, confirmed, step `titles`.
- The cold reader looks for what is broken, never for what is left unsaid (#496): a title raises a question. Four faults only; one counts when its words are quoted from the text, and `unnatural` also needs a rewriting. `unnatural` is a doubt (ranked last, shown), the others drop the half.
- Each half is judged alone; a half is never re-paired with another pair's. A refused pair stays in « Titres écartés » and can be chosen: the person has the last word.
- Nothing is applied without a choice. A chosen title goes through the normal script save and keeps « Script » validated; the thumbnail text stays in `titles.json`, which is in no fingerprint.
- Titles are short, without emoji, without giving the ending.
- Sentences Louis judged stay in `scripts/eval_titles.py`, never in a prompt.

**Run files**: `titles.json` (5 searches at most).
