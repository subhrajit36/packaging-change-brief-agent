"""Artwork PDF -> semantic elements (deterministic, no AI).

Pipeline (each step is a small function below):
  1. `_text_objects`  read glyphs with `page.get_texttrace()` and group them by
     `seqno` (one PDF text object). This handles curved text for free: every
     glyph on an arc shares one seqno, so "PACKED WITH GOODNESS" comes out whole.
  2. Drop dieline guide text by its PDF *layer* (optional content group
     "Dimensions and text"), with a text/colour list as a fallback.
  3. Dedupe: the arcs are drawn 3-5 times (fill + stroke outlines). Identical
     (text, bbox) objects collapse to one, preferring the fill copy.
  4. Occlusion: a text object is *hidden* if an opaque fill drawn later in the
     content stream covers it. This finds the leftover EU nutrition table with
     no hardcoded coordinates.
  5. Panels come from the red dieline cut lines in `page.get_drawings()`, named
     by the guide labels ("Back panel", ...) that sit inside each column.
  6. Rules map text objects to stable ids (`back.ingredients`, ...). The US
     Nutrition Facts panel is rebuilt row by row from glyph baselines because
     kerning splits it into fragments ("T" + "otal " + "F" + "a" + "t 15g").
  7. Vector/raster graphics without text (logos, marks, barcode, photos) are
     registered from a known list, but only kept if drawings/images really
     exist in that box, so a different artwork never gets phantom logos.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import pymupdf

from .models import BBox, Element, Panel, ParsedArtwork

RENDER_DPI = 150
GUIDE_LAYER_RE = re.compile(r"dimension|guide|dieline|technical|cutter|crease", re.I)
GUIDE_TEXT = {
    "front panel", "principal display panel", "orientation", "art orientation", "back panel",
    "left panel", "right panel", "bottom panel", "top panel", "copy free", "gl1",
}
GUIDE_CODE_RE = re.compile(r"^\d,\d[A-Z0-9 ]+$")  # e.g. "2,1M2S1I0O0 1B2"
GUIDE_BLUE = 0x3853A4


def norm_ws(s: str) -> str:
    """Whitespace normalisation used everywhere text is compared."""
    return re.sub(r"\s+", " ", s.replace(" ", " ")).strip()


# ---------------------------------------------------------------- 1. text objects
@dataclass
class Glyph:
    ch: str
    x0: float
    y0: float
    x1: float
    y1: float
    ox: float  # origin (baseline) x
    oy: float  # origin (baseline) y
    size: float
    font: str


@dataclass
class TextObj:
    seqno: int
    kind: int  # 0 fill, 1 stroke, 3 invisible
    layer: str
    font: str
    size: float
    color: int
    glyphs: list[Glyph]
    horizontal: bool
    bbox: pymupdf.Rect = field(default_factory=pymupdf.Rect)
    copies: int = 1
    hidden_by: int | None = None

    @property
    def lines(self) -> list[str]:
        """Split into lines by baseline jumps. Curved text stays one line."""
        if not self.horizontal:
            return [norm_ws("".join(g.ch for g in self.glyphs))]
        out: list[list[Glyph]] = [[]]
        for g in self.glyphs:
            cur = out[-1]
            if cur and abs(g.oy - cur[-1].oy) > 0.5 * g.size:
                out.append([])
            out[-1].append(g)
        return [norm_ws("".join(g.ch for g in line)) for line in out if line]

    @property
    def text(self) -> str:
        return norm_ws(" ".join(self.lines))

    @property
    def line_widths(self) -> list[float]:
        if not self.horizontal:
            return []
        out: list[list[Glyph]] = [[]]
        for g in self.glyphs:
            if out[-1] and abs(g.oy - out[-1][-1].oy) > 0.5 * g.size:
                out.append([])
            out[-1].append(g)
        res = []
        for line in out:
            ink = [g for g in line if g.ch.strip()]
            if ink:
                res.append(round(max(g.x1 for g in ink) - min(g.x0 for g in ink), 1))
        return res


def _color_int(c) -> int:
    if isinstance(c, int):
        return c
    if not c:
        return 0
    if len(c) == 3:
        r, g, b = (int(round(v * 255)) for v in c)
        return (r << 16) | (g << 8) | b
    return 0


def _text_objects(page: pymupdf.Page) -> list[TextObj]:
    objs: dict[int, TextObj] = {}
    for sp in page.get_texttrace():
        glyphs = [
            Glyph(chr(c[0]), *c[3], c[2][0], c[2][1], sp["size"], sp["font"])
            for c in sp["chars"]
        ]
        horiz = abs(sp["dir"][1]) < 0.02 and sp["dir"][0] > 0
        o = objs.get(sp["seqno"])
        if o is None:
            o = objs[sp["seqno"]] = TextObj(
                sp["seqno"], sp["type"], sp.get("layer") or "", sp["font"], sp["size"],
                _color_int(sp.get("color")), [], horiz,
            )
        o.glyphs.extend(glyphs)
        o.horizontal = o.horizontal and horiz
        o.bbox |= pymupdf.Rect(sp["bbox"])
    return list(objs.values())


# ---------------------------------------------------------------- 2-4. clean-up
def _is_guide(o: TextObj) -> bool:
    if o.layer and GUIDE_LAYER_RE.search(o.layer):
        return True
    t = o.text.lower()
    return t in GUIDE_TEXT or bool(GUIDE_CODE_RE.match(o.text)) or (
        o.color == GUIDE_BLUE and o.size >= 14
    )


def _dedupe(objs: list[TextObj]) -> list[TextObj]:
    """Collapse stroke/outline copies of the same text drawn in the same place."""
    seen: dict[tuple, TextObj] = {}
    for o in objs:
        # whitespace-only objects are kept: the NF panel draws some word spaces
        # as separate text objects ("Incl. 0g" + " " + "Added Sugars")
        key = (o.text, *(round(v) for v in o.bbox))
        if key in seen:
            keep = seen[key]
            keep.copies += 1
            if keep.kind != 0 and o.kind == 0:  # prefer the fill copy
                o.copies = keep.copies
                seen[key] = o
        else:
            seen[key] = o
    return list(seen.values())


def _mark_occluded(objs: list[TextObj], page: pymupdf.Page) -> None:
    """Text is hidden if an opaque fill drawn *after* it fully covers it."""
    fills = [
        d for d in page.get_drawings()
        if d["type"] in ("f", "fs") and d.get("fill") is not None and (d.get("fill_opacity") or 1) > 0.9
    ]
    for o in objs:
        for d in fills:
            if d["seqno"] > o.seqno and d["rect"].contains(o.bbox):
                o.hidden_by = d["seqno"]
                break


# ---------------------------------------------------------------- 5. panels
PANEL_LABELS = {"back panel": "back", "right panel": "right", "front panel": "front", "left panel": "left"}
PANEL_NAMES = {
    "back": "Back panel", "right": "Right side panel", "front": "Front (main display) panel",
    "left": "Left side panel",
}


def _panels(page: pymupdf.Page, guide: list[TextObj]) -> list[Panel]:
    """Columns from vertical red cut lines, rows from horizontal ones."""
    xs: set[int] = set()
    ys: set[int] = set()
    for d in page.get_drawings():
        c = d.get("color")
        if not c or not (c[0] > 0.8 and c[1] < 0.3 and c[2] < 0.3):
            continue
        for it in d["items"]:
            if it[0] != "l":
                continue
            a, b = it[1], it[2]
            if abs(a.x - b.x) < 0.5 and abs(a.y - b.y) > 30:
                xs.add(round(a.x))
            if abs(a.y - b.y) < 0.5 and abs(a.x - b.x) > 30:
                ys.add(round(a.y))
    xs_l = _cluster(sorted(xs))
    ys_l = _cluster(sorted(ys))
    if len(xs_l) < 4 or len(ys_l) < 3:  # fallback: the measured layout of this carton
        xs_l, ys_l = [46, 443, 669, 1066], [171, 401, 854]
    right_edge = 1285.0
    cols = list(zip(xs_l, xs_l[1:] + [right_edge]))
    # name each column by the guide label sitting inside it ("Back panel" etc.)
    names: list[str] = []
    for i, (x0, x1) in enumerate(cols):
        name = None
        for g in guide:
            key = g.text.lower()
            if key in PANEL_LABELS and x0 <= (g.bbox.x0 + g.bbox.x1) / 2 <= x1 and ys_l[1] < g.bbox.y0 < ys_l[2]:
                name = PANEL_LABELS[key]
        names.append(name or ["back", "right", "front", "left"][i % 4])
    top, mid, bot = ys_l[0], ys_l[1], ys_l[2]
    out: list[Panel] = []
    for (x0, x1), n in zip(cols, names):
        out.append(Panel(id=n, label=PANEL_NAMES[n], bbox=(x0, mid, x1, bot)))
        out.append(Panel(id=f"{n}_top_flap", label=f"Top flap above {PANEL_NAMES[n].lower()}", bbox=(x0, top, x1, mid)))
        out.append(Panel(id=f"{n}_bottom_flap", label=f"Bottom flap below {PANEL_NAMES[n].lower()}", bbox=(x0, bot, x1, bot + 300)))
    return out


def _cluster(vals: list[int], tol: int = 4) -> list[int]:
    out: list[int] = []
    for v in vals:
        if not out or v - out[-1] > tol:
            out.append(v)
    return out


def panel_of(bbox: BBox | pymupdf.Rect, panels: list[Panel]) -> str:
    x0, y0, x1, y1 = tuple(bbox)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    for p in panels:
        px0, py0, px1, py1 = p.bbox
        if px0 <= cx <= px1 and py0 <= cy <= py1:
            return p.id
    return "glue_flap"


# ---------------------------------------------------------------- 6. semantic rules
# (id suffix, label, regex on normalised text). First match wins; the panel
# prefix is added from geometry, so the same rule works on any panel.
TEXT_RULES: list[tuple[str, str, str]] = [
    ("ingredients", "Ingredient list", r"^INGREDIENTS:"),
    ("allergen_statement", "Allergen statement", r"^ALLERGEN INFORMATION"),
    ("dietary_info", "Dietary information", r"^DIETARY INFORMATION"),
    ("organic_statement", "Organic / dietary statement", r"^All our products are certified organic"),
    ("storage", "Storage instructions", r"^Store in a cool"),
    ("produced_by", "\"Produced by\" line", r"^PRODUCED BY"),
    ("tagline", "Marketing tagline", r"tail fins|^Berry good mornings"),
    ("net_weight", "Net weight", r"^(NET WT.*|\d+(\.\d+)?\s?(g|kg|oz))$"),
    ("berry_crunch_badge", "BERRY CRUNCH badge", r"^BERRY CRUNCH$"),
    ("packed_with_goodness", "\"PACKED WITH GOODNESS\" arc", r"^PACKED WITH GOODNESS$"),
    ("high_grain", "HIGH-GRAIN claim", r"^HIGH-GRAIN$"),
    ("no_added_sugar", "\"No Added Sugar\" badge", r"^NO ADDED SUGAR$"),
    ("oven_baked", "\"Oven Baked\" badge", r"^OVEN BAKED$"),
    ("gmo_free", "\"GMO Free\" badge", r"^GMO FREE$"),
    ("esko_lockup", "\"Packaging powered by\" text", r"^PACKAGING POWERED BY"),
]

NF_ROWS: list[tuple[str, str, str]] = [
    ("heading", "Nutrition Facts heading", r"^Nutrition Facts$"),
    ("servings_per_container", "Servings per container", r"servings per container"),
    ("serving_size", "Serving size", r"^Serving size"),
    ("amount_per_serving", "\"Amount per serving\"", r"^Amount per serving"),
    ("calories", "Calories", r"^Calories"),
    ("dv_header", "% Daily Value header", r"^% Daily Value"),
    ("total_fat", "Total Fat", r"^Total Fat"),
    ("saturated_fat", "Saturated Fat", r"^Saturated Fat"),
    ("trans_fat", "Trans Fat", r"^Trans Fat"),
    ("cholesterol", "Cholesterol", r"^Cholesterol"),
    ("sodium", "Sodium", r"^Sodium"),
    ("total_carbohydrate", "Total Carbohydrate", r"^Total Carbohydrate"),
    ("dietary_fiber", "Dietary Fiber", r"^Dietary Fiber"),
    ("total_sugars", "Total Sugars", r"^Total Sugars"),
    ("added_sugars", "Added Sugars", r"Added Sugars"),
    ("protein", "Protein", r"^Protein"),
    ("vitamin_d", "Vitamin D", r"^Vitamin D"),
    ("calcium", "Calcium", r"^Calcium"),
    ("iron", "Iron", r"^Iron"),
    ("potassium", "Potassium", r"^Potassium"),
]

# Back-panel front-of-pack style nutrient icons (circle + % pill), one per row.
GDA_NAMES = ["calories", "fat", "saturates", "sugars", "salt"]


def _nf_rows(objs: list[TextObj], box: pymupdf.Rect) -> list[tuple[str, pymupdf.Rect, float, str]]:
    """Rebuild Nutrition Facts rows from glyph baselines inside `box`."""
    glyphs = [g for o in objs if o.hidden_by is None and box.contains(o.bbox) for g in o.glyphs]
    glyphs.sort(key=lambda g: g.oy)
    rows: list[list[Glyph]] = []
    for g in glyphs:
        if rows and abs(g.oy - rows[-1][0].oy) < 1.6:
            rows[-1].append(g)
        else:
            rows.append([g])
    out = []
    for r in rows:
        r.sort(key=lambda g: g.ox)
        s = ""
        for i, g in enumerate(r):
            if i and g.x0 - r[i - 1].x1 > 0.3 * g.size and not s.endswith(" "):
                s += " "
            s += g.ch
        rect = pymupdf.Rect(min(g.x0 for g in r), min(g.y0 for g in r), max(g.x1 for g in r), max(g.y1 for g in r))
        out.append((norm_ws(s), rect, max(g.size for g in r), r[0].font))
    return out


def _nf_box(objs: list[TextObj], page: pymupdf.Page) -> pymupdf.Rect | None:
    head = next((o for o in objs if o.text == "Nutrition Facts" and o.hidden_by is None), None)
    if not head:
        return None
    best = None
    for d in page.get_drawings():
        r = d["rect"]
        if d["type"] in ("f", "fs") and r.contains(head.bbox) and r.height > 100 and r.width < 300:
            if best is None or r.get_area() < best.get_area():
                best = r
    return best


# ---------------------------------------------------------------- 7. known graphics
# Elements with no text layer. Bboxes measured from page.get_drawings() /
# get_image_info() on the sample carton (see docs/decisions.md).
KNOWN_GRAPHICS: list[tuple[str, str, str, BBox]] = [
    ("back.barcode", "barcode", "UPC barcode", (76.1, 785.3, 174.9, 833.8)),
    ("back.usda_organic", "graphic", "USDA Organic seal", (272.0, 742.0, 334.0, 800.0)),
    ("back.logo", "graphic", "Dancing Fish logo (back)", (91.7, 410.7, 188.3, 486.5)),
    ("back.produced_by_logo", "graphic", "Dancing Fish logo in \"Produced by\" lockup", (352.9, 770.2, 392.0, 799.4)),
    ("back.product_photo", "image", "Product photography (back)", (240.0, 462.0, 443.0, 754.0)),
    ("front_top_flap.logo", "graphic", "Dancing Fish logo (front top flap)", (770.1, 230.2, 960.7, 379.9)),
    ("front_top_flap.certified_vegan", "graphic", "Certified Vegan mark (vegan.org)", (980.0, 315.6, 1046.2, 381.8)),
    ("front.product_photo", "image", "Product photography (front)", (669.0, 470.0, 1066.0, 854.0)),
    ("left.recycle_mark", "graphic", "Recyclable paperboard mark", (1154.2, 425.3, 1194.8, 465.3)),
    ("left.esko_logo", "graphic", "Esko logo", (1190.8, 811.5, 1254.8, 829.4)),
    ("right.background", "graphic", "Purple background (right side panel)", (443.0, 401.0, 669.0, 854.0)),
]


def _graphic_present(page: pymupdf.Page, bbox: BBox) -> bool:
    r = pymupdf.Rect(bbox)
    if any(r.intersects(pymupdf.Rect(i["bbox"])) for i in page.get_image_info()):
        return True
    return any(r.contains(d["rect"]) or r.intersects(d["rect"]) for d in page.get_drawings() if d["rect"].get_area() < r.get_area() * 4)


# ---------------------------------------------------------------- main entry
def _to_bbox(r: pymupdf.Rect) -> BBox:
    return (round(r.x0, 1), round(r.y0, 1), round(r.x1, 1), round(r.y1, 1))


def parse_artwork(pdf_path: str | Path) -> ParsedArtwork:
    doc = pymupdf.open(str(pdf_path))
    page = doc[0]
    raw = _text_objects(page)
    guide = [o for o in raw if _is_guide(o)]
    objs = _dedupe([o for o in raw if not _is_guide(o)])
    _mark_occluded(objs, page)
    panels = _panels(page, guide)
    elements: list[Element] = []
    used: set[int] = set()
    taken_ids: set[str] = set()

    def add(el: Element) -> None:
        base, n = el.id, 2
        while el.id in taken_ids:  # e.g. two GRANOLA wordmarks on one panel
            el.id = f"{base}_{n}"
            n += 1
        taken_ids.add(el.id)
        elements.append(el)

    # --- Nutrition Facts panel, row by row
    nf = _nf_box(objs, page)
    if nf is not None:
        p = panel_of(nf, panels)
        add(Element(id=f"{p}.nutrition_facts", panel=p, label="US Nutrition Facts panel", kind="graphic", bbox=_to_bbox(nf)))
        rows = _nf_rows(objs, nf)
        footnote = [r for r in rows if r[2] <= 6.5 and r[1].y0 > nf.y0 + (nf.height * 0.8)]
        for text, rect, size, font in rows:
            if (text, rect, size, font) in footnote:
                continue
            for rid, label, rx in NF_ROWS:
                if re.search(rx, text):
                    add(Element(id=f"{p}.nutrition_facts.{rid}", panel=p, label=f"Nutrition Facts: {label}", kind="text",
                                text=text, lines=[text], bbox=_to_bbox(rect), font=font, size=round(size, 1)))
                    break
        if footnote:
            r = footnote[0][1]
            for f in footnote[1:]:
                r |= f[1]
            add(Element(id=f"{p}.nutrition_facts.footnote", panel=p, label="Nutrition Facts: % DV footnote", kind="text",
                        text=norm_ws(" ".join(f[0] for f in footnote)), lines=[f[0] for f in footnote],
                        bbox=_to_bbox(r), font=footnote[0][3], size=footnote[0][2]))
        used |= {id(o) for o in objs if nf.contains(o.bbox) and o.hidden_by is None}

    # --- hidden layers (occluded text) grouped into one element per occluder
    hidden: dict[int, list[TextObj]] = {}
    for o in objs:
        if o.hidden_by is not None:
            hidden.setdefault(o.hidden_by, []).append(o)
            used.add(id(o))
    for grp in hidden.values():
        grp = [o for o in grp if o.text]
        r = pymupdf.Rect()
        for o in grp:
            r |= o.bbox
        p = panel_of(r, panels)
        lines = [o.text for o in grp]
        eu = any("Typical Values" in t for t in lines)
        add(Element(
            id=f"{p}.{'eu_nutrition_hidden' if eu else 'hidden_text'}", panel=p,
            label="Hidden EU nutrition table (leftover layer)" if eu else "Hidden text (leftover layer)",
            kind="text", text=norm_ws(" | ".join(lines)), lines=lines, bbox=_to_bbox(r), font=grp[0].font,
            size=round(grp[0].size, 1), hidden=True,
            notes=["Covered by an opaque fill drawn later in the file; not visible in print. Should be deleted from the art file."],
        ))

    # --- back-panel nutrient icons: cluster small text left of the ingredients by row
    icon_objs = [o for o in objs if id(o) not in used and o.size <= 10.5 and o.bbox.x1 < 125 and 590 < o.bbox.y0 < 730]
    if icon_objs:
        bands: list[list[TextObj]] = []
        for o in sorted(icon_objs, key=lambda o: o.bbox.y0):
            if bands and o.bbox.y0 - min(b.bbox.y0 for b in bands[-1]) < 22:
                bands[-1].append(o)
            else:
                bands.append([o])
        group = pymupdf.Rect()
        for o in icon_objs:
            group |= o.bbox
        gp = panel_of(group, panels)
        add(Element(id=f"{gp}.nutrient_icons", panel=gp, label="Front-of-pack nutrient icons (all 5)", kind="graphic",
                    text=None, bbox=_to_bbox(group), notes=["Group of the 5 per-serving icons; values depend on recipe."]))
        for name, band in zip(GDA_NAMES, bands):
            band.sort(key=lambda o: (o.bbox.x0 > 100, o.bbox.y0, o.bbox.x0))  # label/values first, % pill last
            r = pymupdf.Rect()
            for o in band:
                r |= o.bbox
                used.add(id(o))
            text = norm_ws(" ".join(o.text for o in band))
            p = panel_of(r, panels)
            add(Element(id=f"{p}.nutrient_icons.{name}", panel=p, label=f"Nutrient icon: {name.title()}", kind="text",
                        text=text, lines=[text], bbox=_to_bbox(r), font=band[0].font, size=max(o.size for o in band)))

    # --- everything else by text rules
    for o in sorted(objs, key=lambda o: o.seqno):
        if id(o) in used or not o.text:
            continue
        p = panel_of(o.bbox, panels)
        suffix, label = None, None
        for sid, lab, rx in TEXT_RULES:
            if re.search(rx, o.text, re.I):
                suffix, label = sid, lab
                break
        if suffix is None and o.text.upper() == "GRANOLA":
            # big arc on a main panel = wordmark; small horizontal one = part of the "Produced by" lockup
            suffix, label = ("granola_wordmark", "GRANOLA wordmark") if o.size > 20 else ("produced_by_granola", "\"GRANOLA\" in Produced-by lockup")
        if suffix is None:
            suffix, label = f"text_{o.seqno}", f"Text: {o.text[:30]}"
        notes = []
        if o.copies > 1:
            notes.append(f"Drawn {o.copies}x (fill + outline strokes); deduplicated.")
        if not o.horizontal:
            notes.append("Curved/rotated text.")
        add(Element(id=f"{p}.{suffix}", panel=p, label=label, kind="text", text=o.text, lines=o.lines,
                    bbox=_to_bbox(o.bbox), font=o.font, size=round(o.size, 1), notes=notes,
                    line_widths=o.line_widths))
        used.add(id(o))

    # --- graphics without a text layer
    for gid, kind, label, bbox in KNOWN_GRAPHICS:
        if _graphic_present(page, bbox):
            add(Element(id=gid, panel=gid.split(".")[0], label=label, kind=kind, bbox=bbox,  # type: ignore[arg-type]
                        notes=["Vector/raster artwork with no text layer."]))

    return ParsedArtwork(
        width=page.rect.width, height=page.rect.height, image_scale=RENDER_DPI / 72,
        panels=panels, elements=elements, dropped=sorted({o.text for o in guide if o.text}),
    )


@lru_cache(maxsize=8)
def render_png(pdf_path: str, dpi: int = RENDER_DPI) -> bytes:
    """PNG of page 1. Cached: rendering a 6 MB PDF takes ~1 s."""
    doc = pymupdf.open(pdf_path)
    return doc[0].get_pixmap(dpi=dpi).tobytes("png")


if __name__ == "__main__":  # python -m backend.parser data/artwork.pdf
    import sys

    art = parse_artwork(sys.argv[1] if len(sys.argv) > 1 else "data/artwork.pdf")
    for p in art.panels:
        print("PANEL", p.id, p.bbox)
    for e in art.elements:
        flag = " [HIDDEN]" if e.hidden else ""
        print(f"{e.id:45} {e.kind:8} {str([round(v) for v in e.bbox]):24} {(e.text or '')[:70]}{flag}")
    print("dropped guide text:", art.dropped)
