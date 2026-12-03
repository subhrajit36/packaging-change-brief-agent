# Design decisions

Short notes for the judges' Q&A. Newest at the bottom.

## Parser uses `get_texttrace()` instead of `get_text("dict")`
`get_text("dict")` re-flows glyphs and invents spaces in letter-spaced text ("PAC K AG I N G"). `get_texttrace()` returns the PDF's real strings plus each text object's `seqno` (draw order), `type` (fill/stroke) and optional-content `layer`. Those three fields solve three of the file's quirks without heuristics.

## Curved text: group by text object, not by proximity
Every glyph on an arc ("PACKED WITH GOODNESS") belongs to one PDF text object (same `seqno`), so grouping by `seqno` joins the word exactly. The 3–5 duplicates are fill + stroke outline copies of the same object. We collapse identical (text, bbox) objects and keep the fill copy.

## Guide text is dropped by PDF layer
The dieline labels ("Front panel", "Copy free", "gl1", dimensions) live on the optional-content layer "Dimensions and text"; the artwork is on "DESIGN". We filter by layer name and keep the spec's text list only as a fallback for PDFs without layers.

## Hidden EU table found by occlusion, not by coordinates
A text object is hidden if an opaque fill with a *higher* `seqno` (drawn later, so on top) fully covers it. The white US Nutrition Facts box (seqno 241) covers the EU table (seqno 226–236). The same rule would catch any other leftover layer.

## Panels from the red cut lines, named by guide labels
Vertical/horizontal red strokes give x = 46/443/669/1066 and y = 171/401/854. Each column is named by the guide label ("Back panel") that sits inside it. Hardcoded ranges remain only as a fallback.

## Nutrition Facts rebuilt from glyph baselines
Kerning splits the US NF panel into fragments ("T" + "otal " + "F" + "a" + "t 15g"). Inside the NF box (the smallest white fill around the heading) we cluster glyphs by baseline and sort by x, so each row becomes one element with a stable id (`left.nutrition_facts.total_fat`).

## Graphics without text are a registered list, checked against the file
Logos, certification marks, the barcode and the photos have no text layer, so they are registered with measured bboxes. Each is kept only if drawings or images actually exist in that box, so a different artwork doesn't get phantom logos. **Limitation:** for a new carton these bboxes would need a vision pass (see `llm.py`).

## The barcode digits are not in the text layer
"1 20000 00003 6" is outlined vector art. The validator therefore checks barcode claims against the content sheet's UPC field and labels them `VERIFIED_SHEET` rather than `VERIFIED`.

## Net quantity is computed in code, rounded down
21 CFR 101.105: we compute 600 g = 21.164 oz and round *down* to avoid overstating contents. Packages of 1–4 lb need the dual declaration. Result: `NET WT 21.1 OZ (1 LB 5.1 OZ) 600g`. The LLM calls this as a tool and never does the arithmetic itself. Note that 480 g (16.93 oz) is already over 1 lb, so the current carton was also non-compliant.

## The validator runs inside the loop, and its verdict goes back to the model
`propose_change` doesn't just store a row: it runs `verify_row` immediately and returns `VERIFIED` / `UNVERIFIED` with a concrete hint ("not in back.ingredients, but found verbatim in back.allergen_statement"; "only matches ignoring case"; "closest text there: …"). The model fixes its own mistake in the same run, at the cost of one tool call. Checking only at the end would give a list of bad rows and no chance to repair them. The corrected re-proposal replaces the earlier unverified row instead of duplicating it, both when it fixes the value on the same element and when it moves the same text to the element where it really lives.

## Rules are a safety net, not the primary engine
The deterministic rules (`impact_rules.py`) run **after** every agent pass. They don't overwrite the agent: they only add what is missing, and every addition is labelled with its rule id and emitted as "agent missed X". The rules cover the things that are facts, not judgement: net quantity, servings, added sugars, artwork-vs-sheet diffs, the hidden layer and the barcode placeholder. That means the brief is complete even when the model has a bad run, and the eval can still measure the model on its own (see below). We chose not to make the rules the whole product, because they're triggered by phrasings we anticipated. The agent is what generalises to emails we didn't anticipate.

## Human decisions are locked against re-runs
After the user answers questions, the agent re-runs with the current brief in its prompt. To stop it from undoing a human decision:
- **Edited** and **rejected** rows are hard-locked: no agent or rule update touches them.
- **Accepted** rows can only be updated by a source that starts with "User answer …" (for example, the date-syrup % the user just gave). Such an update sends the row back to `needs_review` with a warning saying why.
- Agent-inferred rows always start as `needs_review`. "Accept safe rows" only accepts rows that are pending, verified and warning-free.
- Conflicts are deduped by description similarity (difflib ratio above 0.8), so a re-run doesn't repeat a conflict in different words.

## Replay fixtures are per run
A fixture is `{"runs": [[turns of pass 1], [turns of pass 2], …]}` and the client is chosen with `run_index = state.run_count`. With a single flat transcript, a re-run would replay pass 1 and re-raise its conflicts. `Recorder.new_run()` keeps a real Ergo session's passes separate, so a recorded run replays exactly. Tool results are never recorded: the tools, validator and rules always run live, so a replay still exercises all the deterministic code.

## The eval reports agent-only and final recall separately
The safety net can lift final recall to 100% on its own, which would hide a weak model. `eval/run.py` therefore reports two numbers for rows, conflicts and questions: **agent-only** (origin email/agent) and **final** (after the rules). The hand-written stub fixture is deliberately weak (agent-only 23% / 14% / 0%), to prove the safety net works. It is labelled "NOT a model", and its numbers are never presented as Ergo's.

## One container, one worker
FastAPI serves the built React app from the same origin, so there's no CORS and only one thing to deploy. Uvicorn runs a single worker, and App Runner is capped at one instance, because a run's live events sit in process memory (`store.LIVE`) for the SSE stream. SSE reconnects carry an event cursor and `start=0`, so a dropped stream (App Runner closes long requests) resumes without starting a second run.
