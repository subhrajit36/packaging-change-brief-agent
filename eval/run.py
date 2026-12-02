"""Headless eval: run -> answer with canned answers -> re-run -> score.

    python -m eval.run                                   # real Ergo (needs AWS)
    python -m eval.run --provider replay --fixture eval/fixtures/stub_partial.json

Reports recall/precision by element id, TWICE:
  * agent-only  rows with origin email/agent (what Ergo found by itself)
  * final       after the deterministic safety net (what the user sees)
plus conflicts, questions, do-not-change and guardrail counts.
"""
from __future__ import annotations

import argparse
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from backend import config
from backend.agent import run_agent
from backend.llm import get_client
from backend.models import SessionState

HERE = Path(__file__).parent


def _has(text: str, groups: list[list[str]]) -> bool:
    t = text.lower()
    return any(all(w.lower() in t for w in g) for g in groups)


def _row_hits(spec: dict, rows) -> bool:
    for r in rows:
        if "element_id" in spec and r.element_id != spec["element_id"]:
            continue
        if "element_id_prefix" in spec and (not r.element_id.startswith(spec["element_id_prefix"])
                                            or r.element_id in spec.get("exclude", [])):
            continue
        if "current_contains" in spec and spec["current_contains"].lower() not in r.current_value.lower():
            continue
        return True
    return False


def score(state: SessionState, exp: dict) -> dict:
    live = [r for r in state.rows if r.status != "rejected"]
    agent_rows = [r for r in live if r.origin in ("email", "agent")]
    acceptable = {s["element_id"] for s in exp["rows_must"] if "element_id" in s}
    prefixes = [s["element_id_prefix"] for s in exp["rows_must"] if "element_id_prefix" in s] + exp["rows_acceptable_prefixes"]

    def precision(rows) -> float:
        if not rows:
            return 0.0
        ok = [r for r in rows if r.element_id in acceptable or any(r.element_id.startswith(p) for p in prefixes)]
        return len(ok) / len(rows)

    def recall(rows) -> tuple[float, list[str]]:
        missed = [s["id"] for s in exp["rows_must"] if not _row_hits(s, rows)]
        return 1 - len(missed) / len(exp["rows_must"]), missed

    conf_text = [c.description for c in state.conflicts]
    agent_conf = [c.description for c in state.conflicts if c.origin == "agent"]
    q_text = [q.question + " " + q.why_needed for q in state.questions]
    agent_q = [q.question + " " + q.why_needed for q in state.questions if q.origin == "agent"]

    def cov(items, texts):
        missed = [i["id"] for i in items if not any(_has(t, i["match"]) for t in texts)]
        return 1 - len(missed) / len(items), missed

    dnc = {d.element_id for d in state.do_not_change}
    agent_dnc = {d.element_id for d in state.do_not_change if d.origin == "agent"}
    ar, am = recall(agent_rows)
    fr, fm = recall(live)
    ac, acm = cov(exp["conflicts_must"], agent_conf)
    fc, fcm = cov(exp["conflicts_must"], conf_text)
    aq, aqm = cov(exp["questions_must"], agent_q)
    fq, fqm = cov(exp["questions_must"], q_text)
    return {
        "rows": {"agent_recall": ar, "agent_missed": am, "agent_precision": precision(agent_rows),
                 "final_recall": fr, "final_missed": fm, "final_precision": precision(live), "n_final": len(live)},
        "conflicts": {"agent_recall": ac, "agent_missed": acm, "final_recall": fc, "final_missed": fcm},
        "questions": {"agent_recall": aq, "agent_missed": aqm, "final_recall": fq, "final_missed": fqm},
        "dnc": {"agent_recall": len(agent_dnc & set(exp["dnc_must"])) / len(exp["dnc_must"]),
                "final_recall": len(dnc & set(exp["dnc_must"])) / len(exp["dnc_must"]),
                "forbidden_listed": sorted(dnc & set(exp["dnc_forbidden"]))},
        "guardrails": {"unverified_rows": [r.id for r in live if r.verification == "UNVERIFIED"],
                       "fabrication_warnings": [r.id for r in live if any("fabricat" in w or "carried over" in w for w in r.warnings)],
                       "tbd_rows": sum("TBD" in r.new_value for r in live)},
        "cost": {"llm_calls": len(state.llm_calls), "tool_calls": len(state.tool_calls),
                 "usd": round(sum(c.cost_usd for c in state.llm_calls), 4),
                 "seconds": round(sum(c.latency_ms for c in state.llm_calls) / 1000, 1)},
    }


def answer_all(state: SessionState, answers: dict) -> None:
    for q in state.questions:
        if not q.answer:
            q.answer = next(a["answer"] for a in answers["questions"] if all(m in q.question.lower() for m in a["match"]))
    for c in state.conflicts:
        if not c.resolution:
            c.resolution = next(a["answer"] for a in answers["conflicts"] if all(m in c.description.lower() for m in a["match"]))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", default=config.LLM_PROVIDER)
    ap.add_argument("--fixture")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    exp = json.loads((HERE / "expected_brief.json").read_text(encoding="utf-8"))
    answers = json.loads((HERE / "answers.json").read_text(encoding="utf-8"))
    st = SessionState(id="eval-" + uuid.uuid4().hex[:6], created_at=datetime.now(timezone.utc).isoformat(),
                      email=config.SAMPLE_EMAIL.read_text(encoding="utf-8"), artwork_path=str(config.SAMPLE_ARTWORK),
                      spec_path=str(config.SAMPLE_SPEC), provider=a.provider)
    llm = get_client(a.provider, a.fixture, run_index=0)
    run_agent(st, llm=llm)
    first = score(st, exp)
    answer_all(st, answers)
    run_agent(st, llm=get_client(a.provider, a.fixture, run_index=1))
    second = score(st, exp)
    if a.json:
        print(json.dumps({"pass1": first, "pass2": second}, indent=1))
        return
    pct = lambda v: f"{v * 100:5.0f}%"  # noqa: E731
    print(f"\nEVAL  provider={a.provider}  model={llm.model}\n")
    print(f"{'':22}{'agent-only':>12}{'final':>10}   missed (final)")
    for k in ("rows", "conflicts", "questions"):
        s = second[k]
        print(f"{k + ' recall':22}{pct(s['agent_recall']):>12}{pct(s['final_recall']):>10}   {', '.join(s['final_missed']) or '-'}")
        if s.get("agent_missed"):
            print(f"{'':22}{'':>12}{'':>10}   agent missed: {', '.join(s['agent_missed'])}")
    r = second["rows"]
    print(f"{'rows precision':22}{pct(r['agent_precision']):>12}{pct(r['final_precision']):>10}   ({r['n_final']} rows)")
    d = second["dnc"]
    print(f"{'do-not-change recall':22}{pct(d['agent_recall']):>12}{pct(d['final_recall']):>10}   forbidden listed: {d['forbidden_listed'] or '-'}")
    g = second["guardrails"]
    print(f"\nguardrails: unverified={g['unverified_rows'] or 0}  fabrication warnings={g['fabrication_warnings'] or 0}  TBD rows={g['tbd_rows']}")
    filled = [x for x in st.rows if x.source.startswith("User answer")]
    print(f"answers applied to {len(filled)} row(s): " + ", ".join(f"{x.id}={x.new_value[:30]!r}" for x in filled))
    c = second["cost"]
    print(f"cost: {c['llm_calls']} model calls, {c['tool_calls']} tool calls, ${c['usd']}, {c['seconds']}s model time")
    must = all(second[k]["final_recall"] == 1 for k in ("rows", "conflicts", "questions"))
    print("\nMUST-CATCH:", "PASS (100%)" if must else "FAIL")


if __name__ == "__main__":
    main()
