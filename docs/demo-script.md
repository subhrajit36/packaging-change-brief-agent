# Demo recording script (target 1:50, hard limit 2:00)

**Setup before recording**
- Start the server with real Ergo (`LLM_PROVIDER=bedrock`, `ERGO_MODEL_ID` set). The header badge must say **Amazon Ergo**. If you can only record in replay mode, say so out loud at 0:15 ("this is a recorded run replayed offline"); never pass it off as live.
- Browser at 1440×900, 100% zoom, light theme. Close other tabs. Start on the upload page.
- Do one warm-up run first, so the Bedrock connection and the PDF render are cached.
- Record at 1080p with the system cursor visible. Use OBS or Windows Game Bar (Win+Alt+R). If a model turn is slow, speed up that stretch 2× in the edit and add a small "2×" caption.

| Time | On screen | Say (roughly) |
|---|---|---|
| 0:00–0:12 | Upload page. Hover over the three inputs, click **Use sample (Berry Crunch)**. | "A brand manager emails a packaging change. A coordinator has to turn that email, the artwork PDF and the content sheet into a precise brief for the designer. ArtBrief does that, and shows its work." |
| 0:12–0:35 | Click **Analyse**. The activity stream fills: list elements, read element, convert net quantity, propose change. Rows appear and red boxes light up on the artwork. | "Amazon Ergo on Bedrock works as an agent with tools. It can only see the artwork through our parser, and every change it proposes is checked against the real PDF text right away." |
| 0:35–0:50 | Point at a **verified** badge, then at an **UNVERIFIED** or warning row, or a validator note in the stream if one appears. | "If it misquotes the current copy or invents a number, the validator says so and the model corrects itself. Anything still unverified can't be bulk-accepted." |
| 0:50–1:05 | Point at the violet **SAFETY NET** events. | "After the agent, deterministic rules catch what it missed: here the net-quantity statement on the front panel, servings, added sugars. Each one is labelled, so you know what the AI found and what the rules found." |
| 1:05–1:15 | Click the net-weight row. The artwork zooms to it. Show `NET WT 21.1 OZ (1 LB 5.1 OZ) 600g`. | "The math is done in code to the US rule, rounded down. The AI never does arithmetic." |
| 1:15–1:30 | Questions panel: click a suggestion chip for the date-syrup %, answer serving size, click **Submit 2 answers & update brief**. TBD rows fill in. | "When it doesn't know, it asks. We never guess a nutrition value or a percentage. Answers flow back in, and the rows you've already decided stay locked." |
| 1:30–1:42 | In the brief table, **accept** one row, **edit** one, **reject** one. Click **Accept N safe rows**. Open the **Do not change** tab briefly. | "A human makes every call. One click accepts only rows that are verified and warning-free. The AI-inferred ones need you." |
| 1:42–1:52 | Click **PDF**. Show the exported brief: the table, annotated artwork, open items. | "The export is the designer's brief: accepted changes, do-not-change list, open questions." |
| 1:52–2:00 | Back to the app. Optionally flash the **Debug** tab. | "The AI proposes, deterministic code verifies, and a person decides. That's ArtBrief." |

**Things that are worth a second of screen time if you're under time**
- The hidden EU nutrition table conflict ("a hidden leftover layer sits under the US Nutrition Facts").
- The sodium 23 mg vs 25 mg sheet mismatch, which nobody asked for but which is real.
- The copy-fit note on the tagline row ("wraps to 3 lines, old: 3 … Fits.").
