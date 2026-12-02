"""Mutations on a SessionState's brief. Agent tools, rules and the API all
go through these, so the invariants live in one place:

* rows are keyed by (element_id, current_value): re-proposing replaces
* a row the user accepted, rejected or edited is LOCKED: the AI can't overwrite it
* every row is re-validated on every write
"""
from __future__ import annotations

import difflib
import re
from typing import Callable

from .context import Context
from .models import AgentEvent, BriefRow, Conflict, DoNotChange, Question, SessionState
from .parser import norm_ws
from .validator import resolve_element, verify_row

Emit = Callable[[str, str, dict | None], None]


def _next_id(prefix: str, existing: list[str]) -> str:
    n = max([int(m.group(1)) for x in existing if (m := re.fullmatch(prefix + r"(\d+)", x))] + [0])
    return f"{prefix}{n + 1}"


def row_key(element_id: str, current: str) -> tuple[str, str]:
    return element_id, norm_ws(current).lower()


def locked(r: BriefRow, source: str = "") -> bool:
    """Edited/rejected rows are hard-locked. Accepted rows can only be updated from the
    user's own answer (e.g. filling a TBD they accepted); they then go back to review."""
    if r.edited or r.status == "rejected":
        return True
    return r.status == "accepted" and "User answer" not in source


def reopen(r: BriefRow, why: str) -> None:
    if r.status == "accepted":
        r.status = "needs_review"
        r.warnings = [w for w in r.warnings if not w.startswith("Updated from")] + [why]


def upsert_row(state: SessionState, ctx: Context, *, element_id: str, current_value: str, new_value: str,
               reason: str, source: str, origin: str, confidence: str, element: str | None = None,
               warnings: list[str] | None = None) -> tuple[BriefRow, str]:
    """Returns (row, action) with action in created|updated|locked."""
    key = row_key(element_id, current_value)
    existing = next((r for r in state.rows if row_key(r.element_id, r.current_value) == key), None)
    if existing is None:  # same element, previous unverified attempt -> replace it
        existing = next((r for r in state.rows if r.element_id == element_id and r.verification == "UNVERIFIED"
                         and r.origin == origin and not locked(r)), None)
    if existing and locked(existing, source):
        return existing, "locked"
    was_accepted = bool(existing and existing.status == "accepted")
    el = resolve_element(element_id, ctx)
    row = existing or BriefRow(id=_next_id("R", [r.id for r in state.rows]), element_id=element_id, element="",
                               current_value="", new_value="", location="", reason="", source="", origin="agent",
                               confidence="med")
    row.element = element or (el.label if el else element_id)
    row.current_value, row.new_value, row.reason, row.source = current_value, new_value, reason, source
    row.origin, row.confidence = origin, confidence  # type: ignore[assignment]
    row.warnings = list(warnings or [])
    row.status = "pending"
    verify_row(row, ctx, state)
    if was_accepted:
        row.status = "needs_review"
        row.warnings.append(f"Updated from {source} after you accepted it: please re-review.")
    if existing is None:
        state.rows.append(row)
    if row.verification in ("VERIFIED", "VERIFIED_SHEET"):
        # a verified re-proposal supersedes an earlier unverified attempt at the same value
        # on another element (the agent cited the wrong id, got told, and fixed it)
        cur = norm_ws(current_value).lower()
        state.rows[:] = [r for r in state.rows if r is row or locked(r) or r.verification != "UNVERIFIED"
                         or norm_ws(r.current_value).lower() != cur]
    return row, "updated" if existing else "created"


def add_conflict(state: SessionState, **kw) -> Conflict:
    # a re-run (or a chatty model) may raise the same conflict again: reuse it
    desc = norm_ws(kw["description"]).lower()
    for c in state.conflicts:
        if difflib.SequenceMatcher(None, desc, norm_ws(c.description).lower()).ratio() > 0.8:
            return c
    c = Conflict(id=_next_id("C", [c.id for c in state.conflicts]), **kw)
    state.conflicts.append(c)
    return c


def add_question(state: SessionState, **kw) -> Question:
    # don't ask the same thing twice
    qn = norm_ws(kw["question"]).lower()
    for q in state.questions:
        if norm_ws(q.question).lower() == qn:
            return q
    q = Question(id=_next_id("Q", [q.id for q in state.questions]), **kw)
    state.questions.append(q)
    return q


def add_dnc(state: SessionState, ctx: Context, element_id: str, reason: str, origin: str = "agent") -> DoNotChange | None:
    if any(d.element_id == element_id for d in state.do_not_change):
        return None
    el = ctx.elements.get(element_id)
    d = DoNotChange(element_id=element_id, element=el.label if el else element_id, reason=reason,
                    bbox=el.bbox if el else None, origin=origin)  # type: ignore[arg-type]
    state.do_not_change.append(d)
    return d


def make_emitter(state: SessionState, sink: Callable[[AgentEvent], None] | None = None) -> Emit:
    def emit(kind: str, message: str, data: dict | None = None) -> None:
        ev = AgentEvent(seq=len(state.events) + 1, kind=kind, message=message, data=data)  # type: ignore[arg-type]
        state.events.append(ev)
        if sink:
            sink(ev)
    return emit
