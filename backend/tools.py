"""Tools exposed to Ergo. Each is deterministic Python over the parsed inputs.

Design notes
* Results are small JSON dicts, never whole documents: keeps tokens (and cost) down.
* `propose_change` returns the validator's verdict, so a wrong citation is
  corrected inside the loop rather than discovered later by the user.
"""
from __future__ import annotations

import difflib
from typing import Any

from .brief import Emit, add_conflict, add_dnc, add_question, upsert_row
from .context import Context
from .models import SessionState
from .netqty import convert_net_quantity
from .parser import norm_ws
from .validator import summarise_for_agent

ORIGINS = ["email", "agent"]  # "rule" and "user" are reserved for code and humans

TOOL_SPECS: list[dict] = [
    {"name": "list_elements", "description": "List artwork elements (id, panel, kind, short text). Optionally filter by panel id: back, front, left, right, back_top_flap, front_top_flap.",
     "input_schema": {"type": "object", "properties": {"panel": {"type": "string"}}}},
    {"name": "get_element", "description": "Full text, bbox (PDF pt), font size, line breaks and notes of one element.",
     "input_schema": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}},
    {"name": "search_artwork", "description": "Fuzzy search all artwork text. Returns matching element ids with the matching snippet. Use before claiming something is or isn't on the pack.",
     "input_schema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}},
    {"name": "list_spec_fields", "description": "List content-sheet field names and short values, plus the nutrition table.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "get_spec_field", "description": "Full value and note of one content-sheet field (use the exact name from list_spec_fields).",
     "input_schema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}},
    {"name": "convert_net_quantity", "description": "US FDA net quantity statement for a weight in grams (rounded down; dual oz + lb/oz declaration for 1-4 lb). Never compute this yourself.",
     "input_schema": {"type": "object", "properties": {"grams": {"type": "number"}}, "required": ["grams"]}},
    {"name": "propose_change", "description": (
        "Add or replace one row of the designer brief. current_value must be copied VERBATIM from the element's text "
        "(a substring is fine, e.g. one ingredient). For content-sheet fields use element_id 'sheet.<Field name>'. "
        "For an element that does not exist yet use a new id like 'front.net_quantity_statement' and current_value '(none)'. "
        "Use 'TBD' in new_value for anything not given (never invent numbers). source = the exact email sentence, or "
        "'User answer Q3'. The result tells you whether the value was verified; fix and re-propose if UNVERIFIED."),
     "input_schema": {"type": "object", "properties": {
         "element_id": {"type": "string"}, "current_value": {"type": "string"}, "new_value": {"type": "string"},
         "reason": {"type": "string"}, "source": {"type": "string"},
         "origin": {"type": "string", "enum": ORIGINS, "description": "email = explicitly requested; agent = your inference"},
         "confidence": {"type": "string", "enum": ["high", "med", "low"]}},
         "required": ["element_id", "current_value", "new_value", "reason", "source", "origin", "confidence"]}},
    {"name": "raise_conflict", "description": "Record a contradiction between the email, the artwork and/or the content sheet (or a regulatory problem) that a human must resolve. Give 2-4 concrete options; put your recommended option first.",
     "input_schema": {"type": "object", "properties": {
         "description": {"type": "string"}, "evidence": {"type": "array", "items": {"type": "string"}, "description": "element ids and/or 'sheet.<Field>'"},
         "options": {"type": "array", "items": {"type": "string"}}, "severity": {"type": "string", "enum": ["blocking", "warning", "info"]}},
         "required": ["description", "evidence", "options"]}},
    {"name": "ask_question", "description": "Ask the user for information that is missing and must not be guessed. blocking=true if the brief cannot be finalised without it.",
     "input_schema": {"type": "object", "properties": {
         "question": {"type": "string"}, "why_needed": {"type": "string"}, "blocking": {"type": "boolean"},
         "suggested_answers": {"type": "array", "items": {"type": "string"}},
         "related_elements": {"type": "array", "items": {"type": "string"}}},
         "required": ["question", "why_needed", "blocking"]}},
    {"name": "mark_do_not_change", "description": "Record an element the designer must leave untouched, with the reason.",
     "input_schema": {"type": "object", "properties": {"element_id": {"type": "string"}, "reason": {"type": "string"}},
                      "required": ["element_id", "reason"]}},
    {"name": "finish", "description": "Call once when the brief is complete. Give a 1-3 sentence summary.",
     "input_schema": {"type": "object", "properties": {"summary": {"type": "string"}}, "required": ["summary"]}},
]


class Tools:
    def __init__(self, state: SessionState, ctx: Context, emit: Emit):
        self.state, self.ctx, self.emit = state, ctx, emit
        self.finished = False
        self.summary: str | None = None

    def dispatch(self, name: str, inp: dict[str, Any]) -> tuple[dict, bool]:
        fn = getattr(self, f"t_{name}", None)
        if fn is None:
            return {"error": f"Unknown tool '{name}'."}, False
        if "_unparseable_input" in inp:
            return {"error": "Tool input was not valid JSON. Please retry."}, False
        try:
            return fn(**inp), True
        except TypeError as e:  # wrong / missing arguments: tell the model, don't crash
            return {"error": f"Bad arguments for {name}: {e}"}, False
        except Exception as e:  # noqa: BLE001
            return {"error": f"{type(e).__name__}: {e}"}, False

    # ---------------------------------------------------------------- read-only
    def t_list_elements(self, panel: str | None = None) -> dict:
        els = [e for e in self.ctx.artwork.elements if not panel or e.panel == panel]
        return {"elements": [{"id": e.id, "panel": e.panel, "kind": e.kind,
                              "text": (e.text or "")[:60] + ("…" if e.text and len(e.text) > 60 else ""),
                              **({"hidden": True} if e.hidden else {})} for e in els],
                "panels": [p.id for p in self.ctx.artwork.panels if any(e.panel == p.id for e in self.ctx.artwork.elements)]}

    def t_get_element(self, id: str) -> dict:
        e = self.ctx.elements.get(id)
        if not e:
            close = difflib.get_close_matches(id, list(self.ctx.elements), n=3)
            raise KeyError(f"No element '{id}'. Did you mean: {close}?")
        return {"id": e.id, "label": e.label, "panel": e.panel, "kind": e.kind, "text": e.text, "lines": e.lines,
                "bbox_pt": e.bbox, "font": e.font, "font_size_pt": e.size, "hidden": e.hidden, "notes": e.notes}

    def t_search_artwork(self, query: str) -> dict:
        q = norm_ws(query).lower()
        hits = []
        for e in self.ctx.artwork.elements:
            t = (e.text or e.label)
            tl = t.lower()
            if q in tl:
                i = tl.index(q)
                hits.append({"id": e.id, "snippet": t[max(0, i - 40): i + len(q) + 40], "score": 1.0})
            else:
                words = tl.split()
                n = max(1, len(q.split()))
                best = max((difflib.SequenceMatcher(None, q, " ".join(words[i:i + n])).ratio()
                            for i in range(max(1, len(words) - n + 1))), default=0)
                if best >= 0.75:
                    hits.append({"id": e.id, "snippet": t[:100], "score": round(best, 2)})
        hits.sort(key=lambda h: -h["score"])
        return {"query": query, "hits": hits[:8], "note": "No matches: the text is not on the artwork." if not hits else None}

    def t_list_spec_fields(self) -> dict:
        s = self.ctx.spec
        return {"fields": {k: v.value[:80] for k, v in s.fields.items()},
                "nutrition_table": {"basis_column": s.nutrition_basis, "rows": s.nutrition}}

    def t_get_spec_field(self, name: str) -> dict:
        f = self.ctx.spec.fields.get(name)
        if not f:
            close = difflib.get_close_matches(name, list(self.ctx.spec.fields), n=3, cutoff=0.3)
            raise KeyError(f"No field '{name}'. Did you mean: {close}?")
        return f.model_dump()

    def t_convert_net_quantity(self, grams: float) -> dict:
        return convert_net_quantity(grams).model_dump()

    # ---------------------------------------------------------------- writes
    def t_propose_change(self, element_id: str, current_value: str, new_value: str, reason: str, source: str,
                         origin: str = "agent", confidence: str = "med") -> dict:
        if origin not in ORIGINS:
            origin = "agent"
        row, action = upsert_row(self.state, self.ctx, element_id=element_id, current_value=current_value,
                                 new_value=new_value, reason=reason, source=source, origin=origin,
                                 confidence=confidence)
        if action == "locked":
            self.emit("warning", f"Agent tried to change {row.id} ({row.element}), which you already "
                                 f"{'edited' if row.edited else row.status}. Kept your version.", {"row_id": row.id})
            return {"row_id": row.id, "result": "LOCKED: the user already reviewed this row; it was not changed."}
        badge = {"VERIFIED": "✓ verified", "VERIFIED_SHEET": "✓ matches sheet", "UNVERIFIED": "⚠ UNVERIFIED",
                 "NOT_APPLICABLE": "new"}[row.verification]
        self.emit("row", f"{'Updated' if action == 'updated' else 'Proposed'} {row.id}: {row.element} → "
                         f"\"{row.new_value[:60]}\" ({badge})", {"row_id": row.id})
        return summarise_for_agent(row)

    def t_raise_conflict(self, description: str, evidence: list[str], options: list[str],
                         severity: str = "warning") -> dict:
        c = add_conflict(self.state, description=description, evidence=evidence, options=options,
                         severity=severity if severity in ("blocking", "warning", "info") else "warning")
        self.emit("conflict", f"Conflict {c.id}: {description[:120]}", {"conflict_id": c.id})
        return {"conflict_id": c.id}

    def t_ask_question(self, question: str, why_needed: str, blocking: bool = False,
                       suggested_answers: list[str] | None = None, related_elements: list[str] | None = None) -> dict:
        q = add_question(self.state, question=question, why_needed=why_needed, blocking=bool(blocking),
                         suggested_answers=suggested_answers or [], related_elements=related_elements or [])
        self.emit("question", f"Question {q.id}{' (blocking)' if q.blocking else ''}: {question[:120]}", {"question_id": q.id})
        return {"question_id": q.id, **({"answer": q.answer} if q.answer else {})}

    def t_mark_do_not_change(self, element_id: str, reason: str) -> dict:
        if element_id not in self.ctx.elements:
            close = difflib.get_close_matches(element_id, list(self.ctx.elements), n=3)
            raise KeyError(f"No element '{element_id}'. Did you mean: {close}?")
        if any(r.element_id == element_id and r.status != "rejected" for r in self.state.rows):
            return {"result": "Not added: this element has a change row in the brief."}
        d = add_dnc(self.state, self.ctx, element_id, reason)
        if d:
            self.emit("dnc", f"Do not change: {d.element}", {"element_id": element_id})
        return {"result": "ok" if d else "already listed"}

    def t_finish(self, summary: str = "") -> dict:
        self.finished, self.summary = True, summary
        return {"result": "ok"}
