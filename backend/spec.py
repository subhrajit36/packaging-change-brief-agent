"""Content sheet (.xlsx) -> Spec.

The sheet is a form, not a table: label/value/note triples sit in columns
A/B/C and D/E/F, grouped under section headings. We read those triples and
the nutrition block, and ignore the formula columns (scaled values) because
they are derived and openpyxl cannot evaluate them anyway.

Known discrepancies with the artwork (honey 9% vs 1%, missing ingredients,
"vegetarians" vs "Vegans", sodium/carbs, a "250g" basis column) are kept as-is:
they are conflicts to surface, not bugs to fix.
"""
from __future__ import annotations

from pathlib import Path

import openpyxl

from .models import Spec, SpecField

NUTRIENTS = {
    "Calories", "Total Fat", "Saturated Fat", "Trans Fat", "Cholesterol", "Sodium", "Total Carbohydrate",
    "Dietary Fiber", "Total Sugars", "Incl. Added Sugars", "Protein", "Vitamin D", "Calcium", "Iron", "Potassium",
}


def _clean(v) -> str:
    # the sheet has en dashes that were saved as U+FFFD; show them as dashes
    return str(v).replace("�", "–").strip()


def load_spec(path: str | Path) -> Spec:
    wb = openpyxl.load_workbook(str(path), data_only=False)
    ws = wb.worksheets[0]
    fields: dict[str, SpecField] = {}
    nutrition: dict[str, dict[str, str]] = {}
    basis = None
    section = ""
    for row in ws.iter_rows(values_only=True):
        cells = list(row) + [None] * 7
        a, b, c, d, e, f = cells[:6]
        if a and not any(cells[1:7]):  # a heading row
            section = _clean(a)
            continue
        if a == "Nutrient Composition":
            basis = _clean(b) if b else None
            continue
        if a in NUTRIENTS:
            nutrition[a] = {"amount": _clean(b) if b is not None else "", "dv": _clean(c) if c is not None else ""}
            continue
        if a == "Field":  # sub-table header
            continue
        for label, value, note in ((a, b, c), (d, e, f)):
            if label and value is not None and not str(value).startswith("="):
                name = _clean(label)
                fields[name] = SpecField(name=name, value=_clean(value), note=_clean(note) if note else None, section=section)
    return Spec(fields=fields, nutrition=nutrition, nutrition_basis=basis)


if __name__ == "__main__":
    import sys

    s = load_spec(sys.argv[1] if len(sys.argv) > 1 else "data/content_sheet.xlsx")
    for k, v in s.fields.items():
        print(f"{k:45} | {v.value[:80]}")
    print("basis", s.nutrition_basis)
    for k, v in s.nutrition.items():
        print(f"  {k:20} {v}")
