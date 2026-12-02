# Design decisions

Short notes for the judges' Q&A. Newest at the bottom.

## Parser uses `get_texttrace()` instead of `get_text("dict")`
`get_text("dict")` re-flows glyphs and invents spaces in letter-spaced text ("PAC K AG I N G"). `get_texttrace()` returns the PDF's real strings plus each text object's `seqno` (draw order), `type` (fill/stroke) and optional-content `layer`. Those three fields solve three of the file's quirks without heuristics.

## Curved text: group by text object, not by proximity
Every glyph on an arc ("PACKED WITH GOODNESS") belongs to one PDF text object (same `seqno`), so grouping by `seqno` joins the word exactly. The 3–5 duplicates are fill + stroke outline copies of the same object. We collapse identical (text, bbox) objects and keep the fill copy.

## Guide text is dropped by PDF layer
The dieline labels ("Front panel", "Copy free", "gl1", dimensions) live on the optional-content layer "Dimensions and text"; the artwork is on "DESIGN". We filter by layer name and keep the spec's text list only as a fallback for PDFs without layers.

## Hidden EU table found by occlusion, not by coordinates
A text object is hidden if an opaque fill with a *higher* `seqno` (drawn later, so on top) fully covers it. The white US Nutrition Facts box (seqno 241) covers the EU table (seqno 226–236). The same rule would catch any other leftover layer.

## Panels from the red cut lines, named by guide labels
Vertical/horizontal red strokes give x = 46/443/669/1066 and y = 171/401/854. Each column is named by the guide label ("Back panel") that sits inside it. Hardcoded ranges remain only as a fallback.

## Nutrition Facts rebuilt from glyph baselines
Kerning splits the US NF panel into fragments ("T" + "otal " + "F" + "a" + "t 15g"). Inside the NF box (the smallest white fill around the heading) we cluster glyphs by baseline and sort by x, so each row becomes one element with a stable id (`left.nutrition_facts.total_fat`).

## Graphics without text are a registered list, checked against the file
Logos, certification marks, the barcode and the photos have no text layer, so they are registered with measured bboxes. Each is kept only if drawings or images actually exist in that box, so a different artwork doesn't get phantom logos. **Limitation:** for a new carton these bboxes would need a vision pass (see `llm.py`).

## The barcode digits are not in the text layer
"1 20000 00003 6" is outlined vector art. The validator therefore checks barcode claims against the content sheet's UPC field and labels them `VERIFIED_SHEET` rather than `VERIFIED`.

## Net quantity is computed in code, rounded down
21 CFR 101.105: we compute 600 g = 21.164 oz and round *down* to avoid overstating contents. Packages of 1–4 lb need the dual declaration. Result: `NET WT 21.1 OZ (1 LB 5.1 OZ) 600g`. The LLM calls this as a tool and never does the arithmetic itself. Note that 480 g (16.93 oz) is already over 1 lb, so the current carton was also non-compliant.
