"""Deterministic guardrails. The AI proposes; this module verifies.

Checks applied to every brief row (agent-, rule- or user-made):
  1. element id exists (else UNVERIFIED, "unknown element")
  2. current value appears verbatim (after whitespace normalisation) in the
     cited element's parsed text. If not, we search all elements and say where
     it really is, so the agent can correct itself.
  3. elements without a text layer (barcode) are checked against the content
     sheet instead (VERIFIED_SHEET); `sheet.<Field>` rows likewise
  4. email-origin rows must quote a sentence that is really in the email
  5. no fabricated numbers: a number in the new value must come from the email,
     the current value, a user answer or the net-quantity tool
"""
from __future__ import annotations

import difflib
import re

from .context import Context
from .models import BriefRow, Element, SessionState
from .netqty import convert_net_quantity
from .parser import norm_ws

EMPTY_CURRENT = {"", "-", "—", "(none)", "none", "n/a", "(new element)", "new"}
NUM_RE = re.compile(r"\d+(?:[.,]\d+)?")
# element families where a model is most tempted to invent numbers
NUMERIC_SENSITIVE = ("nutrition_facts", "nutrient_icons", "barcode", "sheet.Number of Servings", "sheet.BPN")


def location_of(el: Element | None, ctx: Context) -> str:
    """'Back panel, bottom left (x≈76-175, y≈785-834 pt)' from bbox position inside its panel."""
    if el is None:
        return "Not on artwork"
    if el.id.startswith("sheet."):
        return "Content sheet (not printed)"
    p = ctx.panel(el.panel)
    x0, y0, x1, y1 = el.bbox
    if p is None:
        return f"{el.panel} (x≈{x0:.0f}-{x1:.0f}, y≈{y0:.0f}-{y1:.0f} pt)"
    px0, py0, px1, py1 = p.bbox
    cx = ((x0 + x1) / 2 - px0) / max(px1 - px0, 1)
    cy = ((y0 + y1) / 2 - py0) / max(py1 - py0, 1)
    v = "top" if cy < 0.33 else "middle" if cy < 0.66 else "bottom"
    h = "left" if cx < 0.33 else "centre" if cx < 0.66 else "right"
    pos = "whole panel" if (x1 - x0) > 0.8 * (px1 - px0) and (y1 - y0) > 0.8 * (py1 - py0) else f"{v} {h}"
    size = f", {el.size:g} pt" if el.size else ""
    return f"{p.label}, {pos} (x≈{x0:.0f}-{x1:.0f}, y≈{y0:.0f}-{y1:.0f} pt{size})"


def sheet_element(name: str, ctx: Context) -> Element | None:
    f = ctx.spec.fields.get(name)
    if not f:
        return None
    return Element(id=f"sheet.{name}", panel="sheet", label=f"Content sheet: {name}", kind="text", text=f.value,
                   bbox=(0, 0, 0, 0))


def resolve_element(element_id: str, ctx: Context) -> Element | None:
    if element_id.startswith("sheet."):
        return sheet_element(element_id[6:], ctx)
    return ctx.elements.get(element_id)


def find_text_anywhere(value: str, ctx: Context) -> list[str]:
    v = norm_ws(value).lower()
    return [e.id for e in ctx.artwork.elements if e.text and v in norm_ws(e.text).lower()]


def closest_snippet(value: str, text: str) -> str:
    """Best-matching substring of `text` with the same length as `value` (for hints)."""
    words = text.split()
    n = max(1, len(value.split()))
    cands = [" ".join(words[i:i + n]) for i in range(max(1, len(words) - n + 1))]
    best = difflib.get_close_matches(value, cands, n=1, cutoff=0.3)
    return best[0] if best else text[:80]


def allowed_numbers(ctx: Context, state: SessionState | None) -> set[str]:
    src = ctx.email
    if state:
        src += " " + " ".join(q.answer or "" for q in state.questions)
        src += " " + " ".join(c.resolution or "" for c in state.conflicts)
    nums = set(NUM_RE.findall(src))
    for g in re.findall(r"(\d+(?:\.\d+)?)\s?g\b", ctx.email):  # outputs of the net-qty tool are allowed
        nums |= set(NUM_RE.findall(convert_net_quantity(float(g)).statement))
    return {n.replace(",", ".") for n in nums}


def verify_row(row: BriefRow, ctx: Context, state: SessionState | None = None) -> BriefRow:
    warnings: list[str] = []
    el = resolve_element(row.element_id, ctx)
    cur = norm_ws(row.current_value)
    if el is None:
        if row.current_value.strip().lower() in EMPTY_CURRENT:
            row.verification, row.verification_note = "NOT_APPLICABLE", "New element (does not exist on the artwork yet)."
        else:
            row.verification = "UNVERIFIED"
            hits = find_text_anywhere(cur, ctx)
            row.verification_note = (f"Unknown element id '{row.element_id}'."
                                     + (f" The current value was found under: {', '.join(hits)}." if hits else ""))
    elif cur.lower() in EMPTY_CURRENT:
        row.verification, row.verification_note = "NOT_APPLICABLE", "Nothing to verify (placeholder/new)."
    elif el.kind == "barcode":
        upc = ctx.spec.fields.get("UPC / Barcode")
        digits = re.sub(r"\D", "", cur)
        if upc and digits and digits == re.sub(r"\D", "", upc.value):
            row.verification, row.verification_note = "VERIFIED_SHEET", "Barcode digits are vector art (no text layer); matched the content sheet UPC."
        else:
            row.verification, row.verification_note = "UNVERIFIED", "Barcode has no text layer and the value does not match the content sheet UPC."
    elif el.text is None:
        row.verification, row.verification_note = "NOT_APPLICABLE", "Graphic element (no text layer); visual check only."
    elif cur in norm_ws(el.text):
        row.verification = "VERIFIED_SHEET" if el.id.startswith("sheet.") else "VERIFIED"
        row.verification_note = "Found verbatim in " + ("the content sheet." if el.id.startswith("sheet.") else f"{el.id}.")
    else:
        row.verification = "UNVERIFIED"
        hits = [h for h in find_text_anywhere(cur, ctx) if h != el.id]
        if cur.lower() in norm_ws(el.text).lower():
            row.verification_note = f"Only matches {el.id} ignoring case; copy the exact capitalisation."
        elif hits:
            row.verification_note = f"Not in {el.id}, but found verbatim in: {', '.join(hits)}. Wrong element id?"
        else:
            row.verification_note = f"Not found verbatim in {el.id}. Closest text there: \"{closest_snippet(cur, el.text)}\""

    # 4. email quotes must be real. A row the user's answer filled in keeps origin="email" (the change
    # itself was requested), but its source is now "User answer Qn", not a quote, so there's nothing to check.
    if row.origin == "email" and "User answer" not in row.source:
        src = norm_ws(row.source).strip('"“”')
        if src and src not in norm_ws(ctx.email) and not any(src in s or s in src for s in ctx.sentences):
            warnings.append("Source quote not found in the email.")

    # 5. invented numbers
    if any(k in row.element_id for k in NUMERIC_SENSITIVE) and "User answer" not in row.source:
        ok = allowed_numbers(ctx, state) | set(NUM_RE.findall(row.current_value))
        bad = [n for n in NUM_RE.findall(row.new_value) if n.replace(",", ".") not in ok]
        if bad:
            warnings.append(f"New value contains number(s) {', '.join(bad)} that are not in the email, the artwork "
                            "or your answers. Possible fabrication: use TBD and ask.")
    # 5b. an ingredient swap must not silently inherit the old ingredient's percentage
    if row.element_id.endswith("ingredients") and "User answer" not in row.source:
        old_name = base_words(row.current_value)
        new_name = base_words(row.new_value)
        pcts = re.findall(r"\d+(?:\.\d+)?%", row.new_value)
        ok = {p for p in re.findall(r"\d+(?:\.\d+)?%", ctx.email)}
        if state:
            ok |= {p for q in state.questions for p in re.findall(r"\d+(?:\.\d+)?%", q.answer or "")}
        carried = [p for p in pcts if p not in ok]
        if carried and old_name and new_name and not (old_name & new_name):
            warnings.append(f"{', '.join(carried)} was carried over from a different ingredient "
                            f"({row.current_value}). The new ingredient's % is unknown: use __% and ask.")

    row.location = location_of(el, ctx) if el else (row.location or "New element: placement to confirm")
    row.bbox = el.bbox if el and not el.id.startswith("sheet.") else row.bbox
    if el and not row.element:
        row.element = el.label
    # keep warnings the agent/rules attached, replace validator ones
    row.warnings = [w for w in row.warnings if not w.startswith(("Source quote", "New value contains"))
                    and "was carried over" not in w] + warnings
    if row.status == "pending" and (row.origin == "agent" or row.verification == "UNVERIFIED" or warnings):
        row.status = "needs_review"
    if warnings and row.confidence == "high":
        row.confidence = "med"
    return row


def base_words(s: str) -> set[str]:
    """Ingredient name words without percentages / parentheses: 'Honey (1%)' -> {'honey'}."""
    return {w for w in re.findall(r"[a-z]+", re.sub(r"\(.*?\)", "", s.lower())) if len(w) > 2}


def summarise_for_agent(row: BriefRow) -> dict:
    """What the agent sees after propose_change: lets it self-correct."""
    out = {"row_id": row.id, "verification": row.verification, "note": row.verification_note,
           "location": row.location, "status": row.status}
    if row.warnings:
        out["warnings"] = row.warnings
    if row.verification == "UNVERIFIED":
        out["action"] = "Fix element_id/current_value and call propose_change again (same element + corrected value replaces this row)."
    return out
