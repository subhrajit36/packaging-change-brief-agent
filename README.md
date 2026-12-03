# ArtBrief: from a change-request email to a verified designer revision brief

**Esko AIForge Hackathon, Problem 1.** ArtBrief reads a packaging change-request email, the current artwork PDF and the content sheet, and produces a revision brief a designer can work from. Every row is checked against the real artwork. Anything the AI is unsure of comes back as a question, not a guess.

![ArtBrief: artwork with change overlays, live agent activity with safety-net events, blocking questions, and the brief table](docs/img/brief.png)

**Demo video (< 2 min):** _link here_ · Deploy guide: [DEPLOY.md](DEPLOY.md)

> **Submission status: please read.** We didn't have Amazon Bedrock access during the hackathon. Our AWS account is on the Free plan, which doesn't unlock Bedrock model access.
>
> - **Built but not run live:** the Ergo integration (`backend/llm.py`: Converse API, `converse_stream`, `toolConfig`, reasoning pass-back, throttling retry) and the App Runner deployment (`Dockerfile`, [DEPLOY.md](DEPLOY.md)). **Neither has been run against live AWS**, so there is no public URL.
> - **What the demo uses:** **offline replay mode** (`LLM_PROVIDER=replay`). The app replays a **hand-written stub transcript** (`eval/fixtures/stub_partial.json`, labelled *NOT a model*). Everything after the model runs for real on every run: the parser, the tools, the validator, the rule engine, the Q&A loop, locking and export.
> - **How it is labelled:** the UI shows an amber **Offline replay** badge, and no number in this README is presented as Ergo's.
> - **No silent failure:** with `LLM_PROVIDER=bedrock` and no credentials, the agent reports `NoCredentialsError: Unable to locate credentials` and the deterministic rules still build the brief.
> - **To run it on real Ergo:** `python scripts/check_bedrock.py --hello`, then set `ERGO_MODEL_ID`, then run `python -m backend.agent --record` followed by `python -m eval.run` (see [§7](#7-evaluation)).

---

## 1. The problem

A brand manager emails: *"we're moving Berry Crunch from 480 g to 600 g, oil is now sunflower only, honey becomes date syrup, swap the tagline, the barcode comes next week."* Before a designer can touch the file, a packaging coordinator has to work out:

- **where** each change lands on a 9-panel dieline, and what the text says there **today**, word for word
- the **knock-on effects** the email never mentions: the US net-quantity statement (oz **and** metric, on the front panel), servings per container, Nutrition Facts, ingredient order, added-sugar labelling, "No Added Sugar" and vegan claims, content-sheet fields
- what must **not** change: logos, certifications, the allergen statement
- what is **contradictory** or **missing**, as questions back to the requester

Doing this by hand is slow, and the errors are expensive: a wrong net weight on a printed carton means a reprint or a recall. An LLM can do the reading and reasoning, but it will also confidently invent a sodium value or misquote the current copy. **The interesting problem is making the AI's mistakes visible and harmless.**

## 2. Approach: the AI proposes, deterministic code verifies

1. **Parse the artwork deterministically** (no OCR, no vision guesswork). PyMuPDF's text trace gives every text object with its bounding box, draw order and PDF layer. From that we rebuild panels from the red dieline strokes and Nutrition Facts rows from glyph baselines. We also detect **hidden text**, such as an EU nutrition table that is covered by a white box on the US artwork.
2. **An Amazon Ergo agent works through tools, not free text.** It can only see the artwork through `list_elements`, `get_element` and `search_artwork`, and only add to the brief through `propose_change`, `raise_conflict`, `ask_question` and `mark_do_not_change`. Every claim cites an element id.
3. **Every proposal is verified the moment it is made, and the result goes back to the model.** If the agent's "current value" isn't on the artwork verbatim, it gets `UNVERIFIED` plus a hint ("not in back.ingredients, but found in back.allergen_statement") and corrects itself in the same run.
4. **A deterministic rule engine is the safety net.** Net-quantity, ingredient, sweetener, copy-fit, barcode and consistency rules run after the agent and add anything it missed. Each addition is labelled *"rule: agent missed X"*, so you can see what the AI did and didn't catch.
5. **A human decides.** Every row is accept / edit / reject. AI-inferred rows start as *needs review*. Answering the questions re-runs the agent with the answers, and the rows you've already decided are locked.
6. **Export** the brief as PDF (accepted rows only, plus an annotated artwork and open items) or XLSX.

## 3. Architecture

```mermaid
flowchart LR
    subgraph Inputs
        E[Change-request email]
        A[Artwork PDF]
        S[Content sheet XLSX]
    end

    A --> P["parser.py<br/>PyMuPDF text trace<br/>panels · layers · hidden text<br/>Nutrition Facts rows"]
    S --> SP["spec.py<br/>content-sheet fields"]
    E --> CX
    P --> CX["context.py<br/>artwork + spec + email sentences"]
    SP --> CX

    CX --> AG
    subgraph AG["agent.py: Ergo tool loop (max 40 tool calls)"]
        direction TB
        LLM["llm.py<br/>Bedrock Converse API<br/>converse_stream + toolConfig"] <--> T["tools.py<br/>list/get/search elements · spec fields<br/>convert_net_quantity · propose_change<br/>raise_conflict · ask_question · finish"]
        T --> V["validator.py<br/>verbatim check · element exists<br/>real email quote · no invented numbers"]
        V -- "VERIFIED / UNVERIFIED + hint<br/>fed back to the model" --> LLM
    end

    AG --> R["impact_rules.py<br/>deterministic safety net<br/>'agent missed X'"]
    R --> B["brief.py<br/>upsert · lock · dedupe"]
    B --> DB[(SQLite)]
    B --> API["main.py: FastAPI<br/>REST + SSE live stream"]
    API --> UI["React UI<br/>artwork overlay · activity stream<br/>Q&A · accept/edit/reject"]
    UI -- "answers → re-run" --> AG
    UI --> X["export.py<br/>PDF + XLSX"]
```

Deployment: one Docker image (FastAPI serves the built React app) on **AWS App Runner**. The image gets Bedrock access through an **IAM instance role**, with no keys in the image. See [DEPLOY.md](DEPLOY.md).

## 4. How we handle uncertainty and wrong AI output

The design starts from one assumption: **the model will sometimes be wrong.** Each way it can fail has a specific guard:

| Failure mode | Guard | What the user sees |
|---|---|---|
| Misquotes the current copy, or cites the wrong element | `validator.py` checks the current value **verbatim** against the parsed element. On a miss, it searches the whole artwork and tells the model where the text really is. The model gets this back as the tool result and retries. | `VERIFIED` / `UNVERIFIED` badge on every row. Unverified rows can't be bulk-accepted. |
| Invents a number (nutrition, serving size, %, barcode) | Any number in a new value must come from the email, the current artwork, a user answer or the net-quantity tool. Otherwise the row is flagged *possible fabrication*. | Amber warning on the row; confidence downgraded. |
| Carries a % over to a different ingredient (*Honey (1%)* becomes *Date Syrup (1%)*) | Rule 5b: a percentage can't move between ingredients with different names unless a source supports it. | Warning: "use __% and ask". |
| Fakes an email quote to make an inference look requested | `origin=email` rows must quote a sentence that really is in the email. Everything inferred is `origin=agent`. | Source column shows the exact quote, or a warning. |
| Does the arithmetic wrong | The net quantity is computed by `netqty.py` (21 CFR 101.105, Decimal, rounded **down**). The model calls it as a tool. | `NET WT 21.1 OZ (1 LB 5.1 OZ) 600g` |
| Misses a knock-on change | `impact_rules.py` runs after every agent pass and adds missing rows, conflicts, questions and do-not-change items, each labelled with the rule id. | Violet "safety net" events: *"agent missed: servings per container"* |
| Guesses when it should ask | The prompt says "TBD + question, never estimate". The rules add blocking questions for nutrition values, serving size and the date-syrup %. | Questions panel with suggested answers; answers fill the TBD rows. |
| Overwrites a human decision on re-run | Edited and rejected rows are **hard-locked**. Accepted rows only change from a "User answer" source, and then go back to *needs review*. | Your decisions stick. |
| Bedrock throttles or fails | Jittered exponential backoff (max 5), reported live. If the model fails, the deterministic rules still run. | "Bedrock is busy, retrying in 4s". |
| One-click "accept all" hides a bad row | **Accept safe rows** only accepts rows that are pending, verified and warning-free. Agent-inferred rows start as *needs review*, so they always need a human. | Needs-review rows stay amber. |

The **Debug** tab logs every model call (latency, tokens, cost, retries) and every tool call (input and output). The screenshot below is from an offline replay, which the amber badge makes clear; the token figures come from the stub transcript.

![Debug tab: per-call latency, tokens, cost and the tool-call log](docs/img/debug.png)

## 5. What it finds in the sample files

Beyond the five changes in the email, the run surfaces real problems already in the files:

- **Net quantity was already non-compliant.** 480 g is 16.9 oz, over 1 lb, so the dual declaration `(1 LB 0.9 OZ)` was already required. The new 600 g needs `NET WT 21.1 OZ (1 LB 5.1 OZ) 600g`, and it has to be on the **front** panel.
- **A hidden EU nutrition table** sits under the US Nutrition Facts box (found by occlusion analysis of draw order).
- **The artwork and content sheet disagree:** sodium is 23 mg on the artwork and 25 mg on the sheet; carbohydrate is 66 g vs 15 g; the sheet's nutrition column is headed "250g"; *Sunflower Seeds* is listed twice; honey is 1% on the artwork and 9% on the sheet; the ingredient lists differ (walnuts, strawberries, flax); the artwork says vegan, while the sheet's dietary field says vegetarian (and the organic statement says "vegetarians (vegan)").
- **An allergen risk outside the email's scope:** tree nuts are actual ingredients, but the allergen statement only says "May Contain". We flag it to regulatory; we don't silently fix it.
- **Claims the change touches:** the pack carries a *Certified Vegan* mark while containing honey, and swapping in date syrup **resolves** that. But date syrup is an **added sugar**, so the "No Added Sugar" claim and the Added Sugars line need review. The new date-syrup % is asked for, not copied from honey.
- **Copy fit:** the new tagline is re-wrapped using the old line's measured glyph widths at the same point size, and the brief says whether it fits.

## 6. AI models and technologies

| Layer | Technology |
|---|---|
| **LLM** | **Amazon Ergo on Amazon Bedrock**, through the boto3 `bedrock-runtime` **Converse API** (`converse_stream`) with native tool use (`toolConfig`). Reasoning blocks are passed back unchanged (with signature) between turns. All model access goes through one module, `backend/llm.py`. *Implemented against the Converse API contract but not yet run against live Bedrock (no access during the hackathon; see the status note at the top).* |
| Agent | A custom tool loop of 11 tools with a 40-call budget, streaming events to the UI over SSE. A `Recorder` turns any real run into a replay fixture for deterministic regression testing. |
| Document AI | **PyMuPDF** `get_texttrace()` for text with layers and draw order, vector drawings for dielines and occlusion, and a 150 dpi render for the viewer. **openpyxl / pandas** for the content sheet. |
| Guardrails | `validator.py`, `impact_rules.py` (about 30 dependency and consistency rules), and `netqty.py` (21 CFR 101.105). |
| Backend | Python 3.12, FastAPI, Pydantic v2, SQLite, ReportLab (PDF export) |
| Frontend | React 19 + TypeScript + Vite + Tailwind v4 + shadcn/ui (Radix) |
| Deploy | Docker, AWS App Runner, IAM instance role for Bedrock |

## 7. Evaluation

`eval/expected_brief.json` is a hand-built answer key for the sample: 13 must-have rows, 7 conflicts, 5 questions, 20 do-not-change items, and 4 items that must **not** be on the do-not-change list. `python -m eval.run` runs the full flow: first pass, answer every question from `eval/answers.json`, re-run. It reports **agent-only** recall (what the model found itself) and **final** recall (after the safety net) **separately**, so the rules can't hide a weak model.

Offline check, with the **hand-written stub transcript** (`eval/fixtures/stub_partial.json`, labelled *NOT a model*). It deliberately catches only a few items, to prove the validator and safety net work:

| | agent-only | final (after rules) |
|---|---|---|
| Rows recall | 23% | **100%** |
| Conflicts recall | 14% | **100%** |
| Questions recall | 0% | **100%** |
| Rows precision | 100% | 100% |
| Fabrication warnings / unverified rows | n/a | 0 / 0 |

> **These are not Ergo's numbers.** They show that the safety net covers whatever the model misses. To measure Ergo itself, run `python -m backend.agent --record` with Bedrock access (it writes `eval/fixtures/ergo_run1.json`), then `python -m eval.run`. Agent-only recall is the honest measure of the model.

Unit tests (`pytest`, 17 tests) cover parser dedupe, the net-quantity converter and the guardrails.

## 8. Run it

**Local (Windows PowerShell)**

```powershell
python -m venv venv; venv\Scripts\activate
pip install -r requirements.txt
cd frontend; npm ci; npm run build; cd ..
copy .env.example .env          # defaults to LLM_PROVIDER=replay (offline, no AWS needed)
                                # for real Ergo: LLM_PROVIDER=bedrock + ERGO_MODEL_ID + AWS credentials
python -m uvicorn backend.main:app --port 8000
# open http://127.0.0.1:8000 → "Use sample (Berry Crunch)" → Analyse
```

Hot reload: `make dev` on macOS/Linux, `powershell -File scripts/dev.ps1` on Windows. Tests: `make test`; eval: `make eval`.

**Docker:** `docker build -t artbrief . ; docker run -p 8080:8080 -e LLM_PROVIDER=replay artbrief`

**Find your Ergo model id:** `python scripts/check_bedrock.py --hello` scans regions for Ergo models and inference profiles, then runs a tool-use test.

## 9. Repository layout

```
backend/   parser, spec, context, llm (only Bedrock touchpoint), agent, tools,
           validator, impact_rules, brief, store, export, main (FastAPI)
frontend/  React app: ArtworkViewer, ActivityStream, QuestionsPanel, BriefTable, DncList, DebugPanel
eval/      expected_brief.json, answers.json, run.py, fixtures/
tests/     pytest: parser dedupe, net quantity, guardrails
scripts/   check_bedrock.py, ui_smoke.py (Playwright), dev.ps1
docs/      decisions.md (design decisions), demo-script.md
```

## 10. Limitations and next steps

- **Graphics without text** (logos, certification marks) come from a registry of measured bounding boxes, each confirmed against the drawings in the file. A new carton would need a vision pass to find them.
- **Copy fit** is estimated from the old line's measured glyph widths, not from a real reflow in the design tool.
- **Single-instance state:** sessions live in SQLite on the container. A team deployment would move them to a managed database.
- **Next:** write the brief back into the artwork as PDF annotations, or as an Esko WebCenter task, so the designer sees each change in place.
