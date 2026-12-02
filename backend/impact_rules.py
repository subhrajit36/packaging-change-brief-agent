"""Hardcoded dependency map + cross-document checks: the safety net.

Runs AFTER the agent. For every implied change / conflict / question / do-not-
change item that follows from the email, it checks whether the agent already
covered it. If not, it adds it with origin="rule" and logs "agent missed X".

Two kinds of rules:
  * dependency rules (R-NW-*, R-ING-*, R-SW-*, R-COPY-*, R-BC-*): triggered by
    deterministic cues in the email ("from 480 g to 600 g", "replacing the honey")
  * consistency checks (C-*): diff the artwork against the content sheet in code
    (ingredient lists, honey %, NF values, dietary claims, allergens). These are
    facts, so they shouldn't depend on the model noticing them.

Rules also make answers actionable without another model call: a question can
carry `fills` (e.g. honey % -> "Date Syrup (__%)"), and some conflict
resolutions add a row (e.g. "add net quantity to the front panel").
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .brief import Emit, add_conflict, add_dnc, add_question, locked, reopen, upsert_row
from .context import Context
from .models import BriefRow, Conflict, Question, SessionState
from .netqty import convert_net_quantity
from .parser import norm_ws

TREE_NUTS = ["almond", "pecan", "walnut", "brazil nut", "cashew", "hazelnut", "pistachio", "macadamia"]
NF = "left.nutrition_facts"


# ---------------------------------------------------------------- helpers
def split_ingredients(text: str) -> list[str]:
    """Split on commas/periods at parenthesis depth 0. Drops the 'INGREDIENTS:' label."""
    text = re.sub(r"^\s*INGREDIENTS:\s*", "", norm_ws(text), flags=re.I)
    out, buf, depth = [], "", 0
    for ch in text:
        depth += ch == "("
        depth -= ch == ")"
        if ch in ",." and depth == 0:
            if buf.strip():
                out.append(buf.strip())
            buf = ""
        else:
            buf += ch
    if buf.strip():
        out.append(buf.strip())
    return out


def base_name(item: str) -> str:
    return norm_ws(re.sub(r"\(.*?\)", "", item)).lower()


def fit_check(lines: list[str], widths: list[float], new_text: str, size: float | None) -> tuple[int, str, bool]:
    """Greedy-wrap new copy using the old copy's measured average glyph width."""
    chars = sum(len(l) for l in lines) or 1
    cw = (sum(widths) / chars) if widths else 6.0
    max_w = max(widths) if widths else 150.0
    out: list[str] = []
    for w in new_text.split():
        cand = (out[-1] + " " + w) if out else w
        if out and len(cand) * cw <= max_w:
            out[-1] = cand
        else:
            out.append(w)
    old_n, new_n = len(lines), len(out)
    fits = new_n <= old_n and all(len(l) * cw <= max_w * 1.02 for l in out)
    msg = (f"Copy-fit: new {len(new_text)} chars vs old {sum(len(l) for l in lines) + len(lines) - 1} chars. "
           f"At the same {size or '?'} pt and max line width {max_w:.0f} pt it wraps to {new_n} line(s) "
           f"(old: {old_n}): " + " / ".join(out) + (". Fits." if fits else ". MAY NOT FIT: designer to check reflow."))
    return new_n, msg, fits


@dataclass
class Triggers:
    weight: tuple[float, float] | None = None
    oil: str | None = None
    swap: tuple[str, str] | None = None  # (old, new) ingredient
    copy: tuple[str, str] | None = None  # (old, new) marketing line
    barcode: bool = False
    sentences: dict | None = None

    @classmethod
    def detect(cls, ctx: Context) -> "Triggers":
        e = norm_ws(ctx.email)
        t = cls(sentences={})

        def sent(*kw: str) -> str:
            return next((s for s in ctx.sentences if all(k.lower() in s.lower() for k in kw)), "")

        if m := re.search(r"from\s+(\d+(?:\.\d+)?)\s*g\s+to\s+(\d+(?:\.\d+)?)\s*g", e, re.I):
            t.weight = (float(m.group(1)), float(m.group(2)))
            t.sentences["weight"] = sent(m.group(1))
        if m := re.search(r"oil is now ([a-z ]+?) only", e, re.I):
            t.oil = m.group(1).strip()
            t.sentences["oil"] = sent("oil")
        if m := re.search(r"replac\w* (?:the )?([a-z ]+?) with ([a-z ]+?)[.,]", e, re.I):
            t.swap = (m.group(1).strip(), m.group(2).strip())
            t.sentences["swap"] = sent(m.group(1))
        quotes = re.findall(r'"([^"]+)"', ctx.email)
        art_text = " ".join(norm_ws(x.text or "") for x in ctx.artwork.elements)
        old = [q for q in quotes if norm_ws(q) in art_text]
        new = [q for q in quotes if norm_ws(q) not in art_text]
        if old and new:
            t.copy = (old[0], new[0])
            t.sentences["copy"] = sent(old[0][:15])
        if re.search(r"barcode|gtin|upc", e, re.I):
            t.barcode = True
            t.sentences["barcode"] = sent("barcode")
        return t


def _has(text: str, groups: list[list[str]]) -> bool:
    t = text.lower()
    return any(all(w.lower() in t for w in g) for g in groups)


class RuleEngine:
    def __init__(self, state: SessionState, ctx: Context, emit: Emit):
        self.s, self.ctx, self.emit = state, ctx, emit
        self.missed: list[str] = []
        self.t = Triggers.detect(ctx)

    # ------------------------------------------------------------ ensure-helpers
    def row(self, rule: str, element_id: str, current: str, new: str, reason: str, *, match: str | None = None,
            confidence: str = "med", warnings: list[str] | None = None, source: str | None = None) -> BriefRow | None:
        for r in self.s.rows:
            if r.element_id == element_id and (match is None or match.lower() in r.current_value.lower()):
                if warnings:  # still attach deterministic warnings (e.g. copy-fit) to the agent's row
                    r.warnings += [w for w in warnings if w not in r.warnings]
                return r
        if element_id not in self.ctx.elements and not element_id.startswith(("sheet.", "front.net_quantity")):
            return None
        row, _ = upsert_row(self.s, self.ctx, element_id=element_id, current_value=current, new_value=new,
                            reason=reason, source=source or f"Rule {rule}", origin="rule", confidence=confidence,
                            warnings=warnings)
        self.missed.append(f"{rule}: {row.element}")
        self.emit("rule", f"Rule {rule} added {row.id}: {row.element} → \"{row.new_value[:50]}\" (agent missed this)",
                  {"row_id": row.id, "rule": rule})
        return row

    def question(self, rule: str, match: list[list[str]], **kw) -> Question:
        for q in self.s.questions:
            if q.rule_id == rule or _has(q.question + " " + q.why_needed, match):
                q.rule_id = q.rule_id or rule
                if kw.get("fills") and not q.fills:
                    q.fills = kw["fills"]
                return q
        q = add_question(self.s, origin="rule", rule_id=rule, **kw)
        self.missed.append(f"{rule}: question '{q.question[:50]}'")
        self.emit("rule", f"Rule {rule} added question {q.id}: {q.question[:90]} (agent missed this)", {"question_id": q.id})
        return q

    def conflict(self, rule: str, match: list[list[str]], **kw) -> Conflict:
        for c in self.s.conflicts:
            if c.rule_id == rule or (c.rule_id is None and _has(c.description, match)):
                c.rule_id = rule
                if kw.get("recommendation") and not c.recommendation:
                    c.recommendation = kw["recommendation"]
                return c
        c = add_conflict(self.s, origin="rule", rule_id=rule, **kw)
        self.missed.append(f"{rule}: conflict '{c.description[:50]}'")
        self.emit("rule", f"Rule {rule} raised conflict {c.id}: {c.description[:90]} (agent missed this)", {"conflict_id": c.id})
        return c

    def dnc(self, element_id: str, reason: str) -> None:
        if element_id not in self.ctx.elements:
            return
        if any(r.element_id == element_id and r.status != "rejected" for r in self.s.rows):
            return
        if add_dnc(self.s, self.ctx, element_id, reason, origin="rule"):
            self.missed.append(f"DNC: {element_id}")

    # ------------------------------------------------------------ main
    def run(self) -> list[str]:
        el = self.ctx.elements
        t = self.t
        ingredients = el.get("back.ingredients")
        items = split_ingredients(ingredients.text) if ingredients and ingredients.text else []

        # ---- net weight
        if t.weight:
            old_g, new_g = t.weight
            src = t.sentences.get("weight") or ""
            nq = convert_net_quantity(new_g)
            nw = el.get("back.net_weight")
            if nw and nw.text:
                self.row("R-NW-1", "back.net_weight", nw.text, f"{new_g:g}g",
                         f"Net weight change {old_g:g} g → {new_g:g} g. See conflict on the US net quantity statement "
                         f"({nq.statement}).", confidence="high", source=src)
            sp = el.get(f"{NF}.servings_per_container")
            ss = el.get(f"{NF}.serving_size")
            if sp and sp.text:
                self.row("R-NW-2", sp.id, sp.text, "TBD servings per container",
                         f"Servings per container depends on contents ({new_g:g} g) ÷ serving size. Awaiting serving size.")
            if ss and ss.text:
                self.row("R-NW-3", ss.id, ss.text, "Serving size TBD g",
                         "Serving size has no unit on the artwork (FDA requires household measure + grams); confirm value for the new pack.")
            m_sp = re.search(r"(\d+)", sp.text or "") if sp else None
            m_ss = re.search(r"(\d+)\s*$", ss.text or "") if ss else None
            math = ""
            if m_sp and m_ss:
                tot = int(m_sp.group(1)) * int(m_ss.group(1))
                math = (f" Note: today {m_sp.group(1)} × {m_ss.group(1)} = {tot} g, which already doesn't match "
                        f"the {old_g:g} g pack.")
            q = self.question("R-NW-Q1", [["serving size"], ["servings per container"]],
                              question=f"What is the serving size in grams for the {new_g:g} g pack?",
                              why_needed=f"Servings per container = {new_g:g} g ÷ serving size, and the serving-size line needs a gram unit.{math}",
                              blocking=True, suggested_answers=["85 g (same as today)", "75 g", "60 g"],
                              related_elements=[x for x in (sp and sp.id, ss and ss.id) if x])
            ss_row = next((r for r in self.s.rows if r.element_id == f"{NF}.serving_size"), None)
            sp_row = next((r for r in self.s.rows if r.element_id == f"{NF}.servings_per_container"), None)
            if not q.fills and ss_row and sp_row:
                q.fills = [{"row_id": ss_row.id, "mode": "serving_size", "pack_g": new_g},
                           {"row_id": sp_row.id, "mode": "servings", "pack_g": new_g}]
            self.question("R-NW-Q2", [["carton"], ["dieline"], ["pack size"], ["volume"]],
                          question=f"Does the carton/dieline change for +{(new_g / old_g - 1) * 100:.0f}% contents?",
                          why_needed="If the carton size changes, every panel's layout and the dieline change too; this brief assumes the same dieline.",
                          blocking=False, suggested_answers=["Same carton, fuller fill", "New dieline: send it to the agency",
                                                             "Ask packaging engineering"])
            front_nw = [x for x in self.ctx.artwork.elements if x.panel == "front" and x.text
                        and re.search(r"\bNET\b|\d\s?(g|oz)\b", x.text, re.I)]
            if not front_nw:
                self.conflict("C-PDP-NETQTY", [["net", "front"], ["net", "principal display"], ["net quantity", "oz"]],
                              description=(f"No net quantity on the front (principal display) panel, and no ounces anywhere. "
                                           f"US rules (21 CFR 101.105) require it in the bottom 30% of the main display panel "
                                           f"in both US customary and metric units. Proposed: \"{nq.statement}\"."),
                              evidence=["back.net_weight", "front"],
                              options=[f"Add \"{nq.statement}\" to the bottom 30% of the front panel",
                                       f"Add it to the front AND use the full statement on the back",
                                       "Leave as is (non-compliant)"],
                              severity="blocking", recommendation=f"Add \"{nq.statement}\" to the front panel.")
            for field_name, new in (("Portions Selected", f"{new_g:g}g"), ("Package Size / Net Weight", f"{new_g:g}g")):
                f = self.ctx.spec.fields.get(field_name)
                if f and str(int(old_g)) in f.value:
                    self.row("R-NW-4", f"sheet.{field_name}", f.value, new, "Content sheet must match the new pack size.",
                             confidence="high")
            bpn = self.ctx.spec.fields.get("BPN")
            if bpn and str(int(old_g)) in bpn.value:
                self.row("R-NW-5", "sheet.BPN", bpn.value, "TBD: new BPN for the 600 g SKU (from label management)",
                         f"BPN encodes the pack size ({bpn.value}); a new SKU normally needs a new BPN.")
            nsp = self.ctx.spec.fields.get("Number of Servings per Package")
            if nsp:
                self.row("R-NW-6", "sheet.Number of Servings per Package", nsp.value, "TBD",
                         "Depends on the serving size answer.")

        # ---- ingredients
        if t.oil or t.swap:
            if t.oil and ingredients:
                old_oil = next((i for i in items if "oil" in i.lower()), None)
                if old_oil:
                    self.row("R-ING-1", "back.ingredients", old_oil, t.oil.title(),
                             "Recipe change: oil is now sunflower only.", match="oil", confidence="high",
                             source=t.sentences.get("oil"))
            if t.swap and ingredients:
                old_name, new_name = t.swap
                old_item = next((i for i in items if old_name.lower() in i.lower()), None)
                if old_item:
                    pct = "__%" if "%" in old_item else ""
                    new_val = f"{new_name.title()}" + (f" ({pct})" if pct else "")
                    r = self.row("R-ING-2", "back.ingredients", old_item, new_val,
                                 f"Recipe change: {old_name} replaced with {new_name}. The percentage is not given.",
                                 match=old_name, confidence="high", source=t.sentences.get("swap"))
                    q = self.question("R-ING-Q1", [[new_name.split()[0], "%"], [new_name.split()[0], "percent"]],
                                      question=f"What percentage of {new_name} should the ingredient list declare?",
                                      why_needed=f"The artwork declares {old_item} (the content sheet says 9%). A characterising ingredient's % can't be guessed.",
                                      blocking=True, suggested_answers=["Same as honey today (1%)", "R&D to confirm"],
                                      related_elements=["back.ingredients"])
                    if r and not q.fills:  # works for the rule's "(__%)" and an agent's guessed "(1%)"
                        q.fills = [{"row_id": r.id, "mode": "pct"}]
            self.question("R-ING-Q2", [["order"], ["descending"]],
                          question="Does the ingredient order change with the new recipe (ingredients are listed by descending weight)?",
                          why_needed="Swapping honey for date syrup, or changing the oil quantity, may change their position in the list.",
                          blocking=False, suggested_answers=["Order unchanged; swap in place", "R&D will send the new order"],
                          related_elements=["back.ingredients"])
            self.question("R-ING-Q3", [["allergen"]],
                          question="Can you confirm that sunflower oil and date syrup introduce no new allergens or 'may contain' statements?",
                          why_needed="The allergen statement is on the do-not-change list only if nothing new is introduced.",
                          blocking=False, suggested_answers=["Confirmed, no new allergens", "Check with QA"],
                          related_elements=["back.allergen_statement"])
            nfp = el.get(NF)
            if nfp:
                self.row("R-ING-3", NF, "(all nutrient values)", "TBD: new values from R&D for the new recipe",
                         "Recipe change (oil, sweetener) changes the nutrient values. Do not estimate.",
                         match="", confidence="high")
            icons = el.get("back.nutrient_icons")
            if icons:
                self.row("R-ING-4", "back.nutrient_icons", "(all 5 icon values)", "TBD: new per-serving values from R&D",
                         "Front-of-pack style icons (Calories 197 kJ/46 kcal, Fat 3.8 g, Saturates 1.1 g, Sugars 2.4 g, Salt 0.4 g) derive from the recipe.",
                         match="", confidence="high")
            self.question("R-ING-Q4", [["nutrition"], ["r&d"], ["nutrient"]],
                          question="Can R&D supply the new Nutrition Facts values (per serving) for the new recipe and pack?",
                          why_needed="Recipe and serving changes alter every nutrient line and the 5 back-panel icons; the brief must not invent them.",
                          blocking=True, suggested_answers=["Values will follow from R&D; release brief with TBD", "Attach values now"],
                          related_elements=[NF, "back.nutrient_icons"])
            # claims elsewhere that mention the old ingredient
            for old in [x for x in ((t.swap or (None,))[0], "rapeseed") if x]:
                for e in self.ctx.artwork.elements:
                    if e.id != "back.ingredients" and not e.hidden and e.text and old.lower() in e.text.lower():
                        self.row("R-ING-5", e.id, e.text, "TBD", f"Mentions '{old}', which is leaving the recipe.")

        # ---- sweetener
        if t.swap and re.search(r"honey|sugar|syrup|sweet", " ".join(t.swap), re.I):
            added = el.get(f"{NF}.added_sugars")
            if added and added.text:
                self.row("R-SW-1", added.id, added.text, "Incl. TBD g Added Sugars TBD%",
                         "Date syrup is an added sugar under FDA rules (21 CFR 101.9(c)(6)(iii)), so 0 g is no longer correct.",
                         confidence="high")
            nas = el.get("back_top_flap.no_added_sugar")
            if nas:
                self.conflict("C-NAS", [["no added sugar"]],
                              description=("The \"NO ADDED SUGAR\" badge (top flap above the back panel) is contradicted by date syrup, "
                                           "and already by coconut sugar and the cane sugar in the crystallized ginger."),
                              evidence=["back_top_flap.no_added_sugar", "back.ingredients", f"{NF}.added_sugars"],
                              options=["Remove the \"No Added Sugar\" badge (recommended)", "Keep it (needs regulatory sign-off)"],
                              severity="blocking", recommendation="Remove the badge.")
            sw = self.ctx.spec.fields.get("Nutritive Sweetener")
            if sw and t.swap[0].lower() in sw.value.lower():
                self.row("R-SW-2", "sheet.Nutritive Sweetener", sw.value,
                         re.sub(t.swap[0], t.swap[1].title(), sw.value, flags=re.I),
                         "Sweetener field must follow the recipe.", confidence="high")
            if t.swap[0].lower() == "honey" and el.get("front_top_flap.certified_vegan"):
                self.conflict("C-VEGAN", [["vegan", "honey"]],
                              description=("Resolved by this change: honey is not vegan, yet the pack carries the Certified Vegan mark and "
                                           "\"Suitable for Vegans\". Replacing honey with date syrup removes the contradiction."),
                              evidence=["front_top_flap.certified_vegan", "back.dietary_info", "back.ingredients"],
                              options=["Acknowledge: keep the vegan mark and claim", "Ask vegan.org to re-confirm certification"],
                              severity="info", recommendation="Keep the mark; consider re-confirming with vegan.org.")

        # ---- marketing copy
        if t.copy:
            old, new = t.copy
            tag = next((e for e in self.ctx.artwork.elements if e.text and norm_ws(old) in norm_ws(e.text)), None)
            if tag:
                _, msg, fits = fit_check(tag.lines, tag.line_widths, new, tag.size)
                r = self.row("R-COPY-1", tag.id, norm_ws(old), new, "Marketing is replacing the line with new copy.",
                             confidence="high", warnings=None if fits else [msg], source=t.sentences.get("copy"))
                # a passing fit check is information for the designer, not a warning that demands review
                if r and fits and "Copy-fit" not in r.reason:
                    r.reason = f"{r.reason} {msg}"

        # ---- barcode
        if t.barcode and el.get("back.barcode"):
            upc = self.ctx.spec.fields.get("UPC / Barcode")
            self.row("R-BC-1", "back.barcode", upc.value if upc else "(barcode)",
                     "EMPTY PLACEHOLDER: new barcode TBD from GS1. Keep size, position and quiet zone.",
                     "New GTIN is pending from GS1; leave an empty placeholder box with the quiet zone preserved.",
                     confidence="high", source=t.sentences.get("barcode"))
            self.question("R-BC-Q1", [["gs1"], ["barcode"], ["gtin"]],
                          question="When will GS1 send the new GTIN, and who will insert it before print?",
                          why_needed="The brief ships with an empty barcode placeholder; someone must own filling it.",
                          blocking=False, suggested_answers=["Next week; agency inserts on receipt", "We insert at pre-press"],
                          related_elements=["back.barcode"])

        self._consistency_checks(items)
        self._do_not_change()
        self.apply_answers()
        return self.missed

    # ------------------------------------------------------------ artwork vs sheet
    def _consistency_checks(self, items: list[str]) -> None:
        el, spec = self.ctx.elements, self.ctx.spec
        sheet_ing = spec.fields.get("Ingredient List")
        if items and sheet_ing:
            s_items = split_ingredients(sheet_ing.value)
            a_pct = {base_name(i): i for i in items}
            s_pct = {base_name(i): i for i in s_items}
            # honey (or any shared item) percentage mismatch
            for name in a_pct.keys() & s_pct.keys():
                pa, ps = re.findall(r"\d+%", a_pct[name]), re.findall(r"\d+%", s_pct[name])
                if pa and ps and pa != ps:
                    self.conflict(f"C-PCT-{name.split()[0].upper()}", [[name.split()[0], "%"], [name.split()[0], "percent"]],
                                  description=f"{a_pct[name]} on the artwork but {s_pct[name]} on the content sheet.",
                                  evidence=["back.ingredients", "sheet.Ingredient List"],
                                  options=[f"Artwork is correct ({pa[0]})", f"Content sheet is correct ({ps[0]})", "Ask R&D"],
                                  severity="warning", recommendation="Ask R&D; this also sets the date syrup %.")
            only_art = [a_pct[n] for n in a_pct if n not in s_pct]
            only_sheet = [s_pct[n] for n in s_pct if n not in a_pct]
            dups = sorted({base_name(i) for i in s_items if [base_name(x) for x in s_items].count(base_name(i)) > 1})
            if only_art or only_sheet:
                desc = ("The content sheet ingredient list doesn't match the artwork. "
                        f"On artwork, missing from sheet: {', '.join(only_art) or 'none'}. "
                        f"On sheet, not on artwork: {', '.join(only_sheet) or 'none'}."
                        + (f" Sheet lists {', '.join(dups)} twice." if dups else ""))
                self.conflict("C-SHEET-INGREDIENTS", [["ingredient", "sheet"], ["walnut"], ["strawberr"]],
                              description=desc, evidence=["back.ingredients", "sheet.Ingredient List"],
                              options=["Artwork is the master; update the content sheet", "Content sheet is the master; update the artwork",
                                       "Ask R&D for the approved list"], severity="warning",
                              recommendation="Treat the artwork as master and correct the sheet (the sheet itself says its list was reconstructed).")
        diet = el.get("back.dietary_info")
        sdiet = spec.fields.get("Dietary Information")
        if diet and diet.text and sdiet and ("vegan" in diet.text.lower()) != ("vegan" in sdiet.value.lower().split("(")[0]):
            self.conflict("C-DIETARY", [["vegetarian"]],
                          description=(f"Dietary information mismatch: artwork says \"{diet.text}\", the content sheet says "
                                       f"\"{sdiet.value[:60]}…\". The back organic statement also says \"suitable for vegetarians (vegan)\"."),
                          evidence=["back.dietary_info", "back.organic_statement", "sheet.Dietary Information"],
                          options=["Vegan is correct (matches the Certified Vegan mark); update the sheet", "Vegetarian is correct; change the artwork"],
                          severity="warning", recommendation="Keep \"Suitable for Vegans\" (date syrup keeps it vegan); fix the sheet.")
        allergen = el.get("back.allergen_statement")
        if allergen and allergen.text and items:
            ing_l = " ".join(items).lower()
            mc = [n for n in TREE_NUTS if n in ing_l and re.search(rf"may contain {n}", allergen.text, re.I)]
            if mc:
                self.conflict("C-ALLERGEN", [["may contain"], ["tree nut"], ["precautionary"]],
                              description=(f"Tree nuts ({', '.join(n + 's' for n in mc)}) are actual ingredients but the allergen "
                                           "statement only says \"May Contain\". Out of scope for this change, but a labelling risk "
                                           "(FALCPA requires a 'Contains' declaration)."),
                              evidence=["back.ingredients", "back.allergen_statement"],
                              options=["Flag to regulatory; keep out of this brief", "Fix in this revision: 'Contains: Tree Nuts (…)'"],
                              severity="warning", recommendation="Flag to regulatory now; fixing it is outside the email's scope.")
        # NF on artwork vs sheet table
        mism = []
        for nutrient, v in spec.nutrition.items():
            key = nutrient.replace("Incl. ", "").lower().replace(" ", "_")
            e = el.get(f"{NF}.{key}")
            if not e or not e.text or not v.get("amount"):
                continue
            amt = re.search(r"(\d+(?:\.\d+)?\s?(?:mcg|mg|g)?)", e.text.split(nutrient.split()[-1])[-1] if nutrient != "Calories" else e.text)
            if amt and norm_ws(amt.group(1)) != norm_ws(v["amount"]):
                mism.append(f"{nutrient}: artwork {amt.group(1)} vs sheet {v['amount']}")
        if mism or (spec.nutrition_basis and spec.nutrition_basis != "per serving"):
            self.conflict("C-SHEET-NF", [["sodium"], ["carbohydrate"], ["250g"]],
                          description=("Nutrition values differ between the artwork and the content sheet: " + "; ".join(mism)
                                       + (f". The sheet's nutrition column is headed \"{spec.nutrition_basis}\", which matches neither "
                                          "the serving (85) nor the pack." if spec.nutrition_basis else "")),
                          evidence=[NF, "sheet.Nutrition Information"],
                          options=["Moot: R&D will supply all new values", "Investigate which source is correct"],
                          severity="info", recommendation="Moot once R&D supplies new values; still worth fixing the sheet.")
        hid = [e for e in self.ctx.artwork.elements if e.hidden]
        for h in hid:
            self.conflict("C-HIDDEN-LAYER", [["hidden"], ["eu"], ["leftover"]],
                          description=(f"A hidden leftover layer sits under the US Nutrition Facts: \"{(h.text or '')[:70]}…\". "
                                       "It doesn't print, but it is stale data in the art file (it would reappear if the panel moved)."),
                          evidence=[h.id], options=["Ask the designer to delete the hidden layer", "Leave it"],
                          severity="info", recommendation="Delete it while the file is open.")

    def _do_not_change(self) -> None:
        brand = "Brand asset: unchanged by this request."
        for eid, reason in [
            ("front_top_flap.logo", brand), ("back.logo", brand), ("back.produced_by_logo", brand),
            ("front.granola_wordmark", brand), ("back.granola_wordmark", brand), ("back.produced_by_granola", brand),
            ("front.packed_with_goodness", brand), ("back.packed_with_goodness", brand),
            ("front.berry_crunch_badge", "Product name badge: unchanged (name stays Berry Crunch)."),
            ("back.berry_crunch_badge", "Product name badge: unchanged (name stays Berry Crunch)."),
            ("front_top_flap.high_grain", "Claim not affected by the change."),
            ("front.product_photo", "Photography not affected."), ("back.product_photo", "Photography not affected."),
            ("right.background", "Purple background: no change."),
            ("back.usda_organic", "Certification mark: no change requested (confirm the new ingredients are organic)."),
            ("front_top_flap.certified_vegan", "Still valid: date syrup is vegan (honey was not)."),
            ("back_top_flap.oven_baked", "Claim not affected."), ("back_top_flap.gmo_free", "Claim not affected."),
            ("left.recycle_mark", "Recycling mark: no change."), ("left.esko_logo", "Esko logo: no change."),
            ("left.esko_lockup", "Esko lockup: no change."),
            ("back.allergen_statement", "Keep, pending your confirmation that the new ingredients add no allergens (see question)."),
            ("back.organic_statement", "Not affected by the change."), ("back.storage", "Not affected by the change."),
            ("back.produced_by", "Not affected by the change."),
            ("back.dietary_info", "\"Suitable for Vegans\" stays true with date syrup."),
            ("left.nutrition_facts.footnote", "Standard FDA footnote: no change."),
        ]:
            self.dnc(eid, reason)

    # ------------------------------------------------------------ answers -> rows
    def apply_answers(self) -> None:
        """Deterministic follow-through on user answers/resolutions (no model call needed)."""
        rows = {r.id: r for r in self.s.rows}
        for q in self.s.questions:
            if not q.answer:
                continue
            num = re.search(r"\d+(?:\.\d+)?", q.answer)
            for f in q.fills:
                r = rows.get(f.get("row_id", ""))
                if not r or locked(r, f"User answer {q.id}") or not num or r.source == f"User answer {q.id}":
                    continue
                n = float(num.group())
                if f["mode"] == "number" and f.get("placeholder", "__") in r.new_value:
                    new = r.new_value.replace(f.get("placeholder", "__"), f"{n:g}")
                elif f["mode"] == "pct" and "%" in q.answer and r.source != f"User answer {q.id}":
                    new = re.sub(r"\((?:__|\d+(?:\.\d+)?)%\)", f"({n:g}%)", r.new_value)
                    if new == r.new_value:
                        new = f"{r.new_value} ({n:g}%)"
                elif f["mode"] == "serving_size" and "TBD" in r.new_value:
                    new = f"Serving size {n:g}g"
                elif f["mode"] == "servings" and "TBD" in r.new_value:
                    sv = f["pack_g"] / n
                    # FDA rounding: >5 servings -> nearest whole number, "about" if not exact
                    exact = abs(sv - round(sv)) < 0.05
                    new = f"{'' if exact else 'about '}{round(sv)} servings per container"
                else:
                    continue
                r.new_value = new
                r.source = f"User answer {q.id}"
                r.reason += f" Filled from your answer to {q.id}."
                if r.status == "accepted":
                    reopen(r, f"Updated from your answer {q.id} after you accepted it: please re-review.")
                else:
                    r.status = "pending"
                self.emit("rule", f"Filled {r.id} from your answer {q.id}: \"{new}\"", {"row_id": r.id})
        for c in self.s.conflicts:
            res = (c.resolution or "").lower()
            if not res:
                continue
            if c.rule_id == "C-PDP-NETQTY" and re.search(r"\badd\b", res) and "leave" not in res:
                g = self.t.weight[1] if self.t.weight else None
                if g:
                    st = convert_net_quantity(g).statement
                    self.row("C-PDP-NETQTY", "front.net_quantity_statement", "(none)", st,
                             "US net quantity statement required in the bottom 30% of the principal display panel.",
                             confidence="high", source=f"User answer {c.id}")
                    if "back" in res:
                        r = next((x for x in self.s.rows if x.element_id == "back.net_weight"), None)
                        if r and not locked(r):
                            r.new_value, r.source = st, f"User answer {c.id}"
            if c.rule_id == "C-NAS" and "remove" in res:
                nas = self.ctx.elements.get("back_top_flap.no_added_sugar")
                if nas:
                    self.row("C-NAS", nas.id, nas.text or "NO ADDED SUGAR", "REMOVE the badge (circle and text)",
                             "Claim is false with date syrup / coconut sugar.", confidence="high", source=f"User answer {c.id}")


def run_rules(state: SessionState, ctx: Context, emit: Emit) -> list[str]:
    eng = RuleEngine(state, ctx, emit)
    missed = eng.run()
    # a new front-panel element has no bbox: place it in the bottom 30% of the front panel for the overlay
    for r in state.rows:
        if r.element_id == "front.net_quantity_statement" and r.bbox is None:
            p = ctx.panel("front")
            if p:
                x0, y0, x1, y1 = p.bbox
                r.bbox = (x0 + 20, y1 - 0.3 * (y1 - y0) + 60, x0 + 200, y1 - 0.3 * (y1 - y0) + 80)
                r.location = "Front (main display) panel, bottom 30% (new element; exact spot is the designer's call)"
    return missed
