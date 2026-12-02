"""The Ergo agent loop: email -> tool calls -> draft brief, then rules + validation.

    python -m backend.agent                      # run on the sample files, print the brief
    python -m backend.agent --provider replay    # offline, replays eval/fixtures/ergo_run1.json
    python -m backend.agent --record             # real Ergo run, saved as a replay fixture
"""
from __future__ import annotations

import json
import time
from typing import Callable

from . import config
from .brief import Emit, make_emitter
from .context import Context
from .impact_rules import run_rules
from .llm import LLMClient, LLMError, get_client, tool_result_message
from .models import AgentEvent, LLMCallLog, SessionState, ToolCallLog
from .tools import TOOL_SPECS, Tools
from .validator import verify_row

SYSTEM_PROMPT = """You are a meticulous packaging artwork coordinator. A brand manager has received a change-request email \
for a US retail carton. Produce a precise revision brief for the design agency using ONLY the tools.

How to work
1. Read the email. List every requested change to yourself (one per instruction).
2. For each change, locate the affected element(s) with list_elements / search_artwork / get_element. Cite element ids for every claim.
3. Call propose_change for each change. current_value must be copied verbatim from get_element text (a substring like a single ingredient is fine). If the result says UNVERIFIED, fix it and propose again.
4. Think through knock-on effects the email did not mention, especially regulatory ones:
   - net quantity statement (use convert_net_quantity; US needs it on the front/principal display panel, in oz AND metric), servings per container, serving size unit
   - Nutrition Facts and any other nutrient displays: values change with recipe; use "TBD" and ask, never estimate
   - ingredient list order (descending by weight) and percentages
   - added sugars labelling (syrups count as added sugar), "No Added Sugar" and similar claims, vegan/allergen claims and certifications
   - content-sheet fields that mention the old value (use element_id "sheet.<Field>")
   - copy fit: new copy must fit the same space at the same font size
   - barcode: if pending, an empty placeholder that keeps the quiet zone
5. Compare the artwork with the content sheet (list_spec_fields / get_spec_field). Raise every contradiction with raise_conflict, giving concrete options with your recommendation first. Also note when the change RESOLVES an existing problem.
6. Ask questions (ask_question) for anything missing. Prefer asking over guessing. Mark blocking=true if the brief can't be final without it.
7. Mark brand assets, certifications and unaffected statements with mark_do_not_change.
8. Call finish with a short summary.

Hard rules
- Never invent numeric values (nutrition, serving size, percentages, barcode, BPN). Use "TBD" plus a question.
- origin="email" only for changes the email explicitly requests, with source = the exact email sentence. Everything you infer is origin="agent".
- If the user has already answered a question, use the answer, with source "User answer Q<n>" (or "User answer C<n>" for a resolved conflict).
- Be efficient: batch independent tool calls in one turn. You have a budget of about {budget} tool calls."""


def build_user_prompt(state: SessionState, ctx: Context) -> str:
    sentences = "\n".join(f"  E{i + 1}: {s}" for i, s in enumerate(ctx.sentences))
    parts = [f"Change-request email:\n\"\"\"\n{ctx.email.strip()}\n\"\"\"\n\nEmail sentences (quote these as sources):\n{sentences}",
             "Panels: " + ", ".join(f"{p.id} ({p.label})" for p in ctx.artwork.panels
                                    if any(e.panel == p.id for e in ctx.artwork.elements))]
    if state.run_count > 0:
        parts.append("This is a RE-RUN after user input. Current brief (rows with status accepted/rejected/edited are locked):\n"
                     + json.dumps([{"row_id": r.id, "element_id": r.element_id, "current": r.current_value, "new": r.new_value,
                                    "status": r.status, "origin": r.origin} for r in state.rows], ensure_ascii=False))
        qa = [{"id": q.id, "question": q.question, "answer": q.answer} for q in state.questions if q.answer]
        cr = [{"id": c.id, "conflict": c.description[:160], "resolution": c.resolution} for c in state.conflicts if c.resolution]
        parts.append("User answers:\n" + json.dumps(qa + cr, ensure_ascii=False, indent=1))
        parts.append("Update affected rows with propose_change (source 'User answer Q<n>'), raise any NEW conflicts/questions "
                     "the answers create, then call finish. Don't repeat questions that are already answered.")
    else:
        parts.append("Start by listing the elements, then work through the email.")
    return "\n\n".join(parts)


def run_agent(state: SessionState, *, llm: LLMClient | None = None, sink: Callable[[AgentEvent], None] | None = None,
              max_tool_calls: int | None = None) -> SessionState:
    """Run one agent pass + rules + validation, mutating `state`. Never raises on model errors."""
    budget = max_tool_calls or config.MAX_TOOL_CALLS
    emit: Emit = make_emitter(state, sink)
    ctx = Context.load(state.artwork_path, state.spec_path, state.email)
    state.running, state.error = True, None
    rerun = state.run_count > 0
    emit("status", "Re-running with your answers…" if rerun else "Reading the email…")
    try:
        llm = llm or get_client(state.provider, run_index=state.run_count)
        if hasattr(llm, "new_run"):
            llm.new_run()  # Recorder: keep each run's turns separate
        state.provider = llm.name
        if llm.name == "replay":
            emit("warning", f"Offline mode: replaying a recorded Ergo transcript ({getattr(llm, 'label', '')}). "
                            "Tool results are computed live.")
        _loop(state, ctx, llm, emit, budget)
    except LLMError as e:
        state.error = str(e)
        msg = ("Bedrock is throttling requests and retries ran out. Your brief is safe; try Re-run in a minute."
               if e.retryable else f"Model call failed ({e.code}). The deterministic rules still ran below.")
        emit("error", msg, {"code": e.code})
    except Exception as e:  # noqa: BLE001
        state.error = f"{type(e).__name__}: {e}"
        emit("error", f"Agent crashed: {state.error}. The deterministic rules still ran below.")

    emit("status", "Running deterministic safety-net rules…")
    missed = run_rules(state, ctx, emit)
    for r in state.rows:  # re-verify everything (answers may have changed numbers)
        verify_row(r, ctx, state)
    if missed:
        kinds = {"changes": sum(1 for m in missed if not m.startswith("DNC") and "question" not in m and "conflict" not in m),
                 "questions": sum(1 for m in missed if "question" in m),
                 "conflicts": sum(1 for m in missed if "conflict" in m),
                 "do-not-change items": sum(1 for m in missed if m.startswith("DNC"))}
        emit("rule", "Safety net added what the agent missed: " + ", ".join(f"{v} {k}" for k, v in kinds.items() if v) + ".",
             {"missed": missed})
    else:
        emit("rule", "Safety net: the agent covered every rule. Nothing added.")
    unverified = [r.id for r in state.rows if r.verification == "UNVERIFIED"]
    if unverified:
        emit("warning", f"{len(unverified)} row(s) could not be verified against the artwork: {', '.join(unverified)}")
    state.run_count += 1
    state.running = False
    open_q = sum(1 for q in state.questions if not q.answer)
    open_c = sum(1 for c in state.conflicts if not c.resolution and c.severity != "info")
    emit("done", f"Done: {len(state.rows)} changes, {open_c} conflicts and {open_q} questions need you.",
         {"rows": len(state.rows), "open_questions": open_q, "open_conflicts": open_c})
    return state


def _loop(state: SessionState, ctx: Context, llm: LLMClient, emit: Emit, budget: int) -> None:
    tools = Tools(state, ctx, emit)
    system = SYSTEM_PROMPT.format(budget=budget)
    messages = [{"role": "user", "content": [{"text": build_user_prompt(state, ctx)}]}]
    n_tools, n_calls = 0, 0
    think_buf: list[str] = []

    def on_delta(kind: str, chunk: str) -> None:
        think_buf.append(chunk)

    def on_retry(attempt: int, wait: float, code: str) -> None:
        emit("warning", f"Bedrock {code}: retrying in {wait:.1f}s (attempt {attempt}/5)…", {"code": code})

    while True:
        think_buf.clear()
        turn = llm.converse(system, messages, TOOL_SPECS, on_delta=on_delta, on_retry=on_retry)
        n_calls += 1
        state.llm_calls.append(LLMCallLog(
            n=len(state.llm_calls) + 1, model=turn.model, latency_ms=turn.latency_ms, input_tokens=turn.input_tokens,
            output_tokens=turn.output_tokens, cost_usd=round(turn.cost_usd, 6), stop_reason=turn.stop_reason,
            tool_calls=[u.name for u in turn.tool_uses], retries=turn.retries))
        if turn.text.strip():
            emit("thinking", turn.text.strip()[:600])
        if not turn.tool_uses:
            if turn.stop_reason == "max_tokens":
                messages += [turn.message, {"role": "user", "content": [{"text": "Continue. Use tools; call finish when done."}]}]
                continue
            break
        results = []
        for u in turn.tool_uses:
            n_tools += 1
            t0 = time.perf_counter()
            if n_tools > budget and u.name != "finish":
                out, ok = {"error": "Tool budget exhausted. Call finish now."}, False
            else:
                out, ok = tools.dispatch(u.name, u.input)
            state.tool_calls.append(ToolCallLog(n=n_tools, name=u.name, input=u.input,
                                                output_summary=json.dumps(out, ensure_ascii=False)[:300], ok=ok,
                                                ms=int((time.perf_counter() - t0) * 1000)))
            if u.name in ("list_elements", "get_element", "search_artwork", "list_spec_fields", "get_spec_field",
                          "convert_net_quantity"):
                arg = next(iter(u.input.values()), "") if u.input else ""
                emit("tool", f"{_tool_verb(u.name)} {arg}".strip() + ("" if ok else f" → error: {out.get('error', '')[:80]}"))
            results.append((u.id, out, ok))
        messages += [turn.message, tool_result_message(results)]
        if tools.finished:
            state.agent_summary = tools.summary
            emit("status", f"Agent finished: {tools.summary or ''}"[:300])
            break
        if n_tools > budget + 5 or n_calls > budget:  # hard stop: the model ignored "call finish"
            emit("warning", f"Stopped the agent at {n_tools} tool calls (budget {budget}).")
            break


def _tool_verb(name: str) -> str:
    return {"list_elements": "Listing artwork elements", "get_element": "Reading element",
            "search_artwork": "Searching artwork for", "list_spec_fields": "Reading the content sheet",
            "get_spec_field": "Reading sheet field", "convert_net_quantity": "Computing US net quantity for (g)"}[name]


if __name__ == "__main__":
    import argparse
    import uuid
    from datetime import datetime, timezone

    from .llm import Recorder

    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", default=config.LLM_PROVIDER)
    ap.add_argument("--fixture")
    ap.add_argument("--record", action="store_true", help="save the run to eval/fixtures/ergo_run1.json")
    a = ap.parse_args()
    st = SessionState(id=uuid.uuid4().hex[:8], created_at=datetime.now(timezone.utc).isoformat(),
                      email=config.SAMPLE_EMAIL.read_text(encoding="utf-8"), artwork_path=str(config.SAMPLE_ARTWORK),
                      spec_path=str(config.SAMPLE_SPEC), provider=a.provider)
    client = get_client(a.provider, a.fixture)
    if a.record:
        client = Recorder(client, config.ROOT / "eval" / "fixtures" / "ergo_run1.json", "Ergo run recorded " + st.created_at[:16])
    run_agent(st, llm=client, sink=lambda ev: print(f"[{ev.kind:8}] {ev.message}"))
    print("\nBRIEF")
    for r in st.rows:
        print(f"{r.id:4} {r.origin:5} {r.verification:14} {r.status:12} {r.element_id:40} {r.current_value[:40]!r:44} -> {r.new_value[:50]!r}")
    for c in st.conflicts:
        print(f"{c.id:4} {c.origin:5} {c.severity:8} {c.description[:110]}")
    for q in st.questions:
        print(f"{q.id:4} {q.origin:5} {'B' if q.blocking else ' '} {q.question[:110]}")
    print("DNC:", len(st.do_not_change), "| LLM calls:", len(st.llm_calls), "| tool calls:", len(st.tool_calls),
          "| cost $", round(sum(c.cost_usd for c in st.llm_calls), 4))
