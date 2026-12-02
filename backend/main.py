"""FastAPI app: /api/* plus the built React app as static files."""
from __future__ import annotations

from fastapi import FastAPI, Response
from fastapi.responses import HTMLResponse

from . import config
from .parser import parse_artwork, render_png

app = FastAPI(title="ArtBrief")


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "provider": config.LLM_PROVIDER, "model": config.ERGO_MODEL_ID or None}


@app.get("/api/artwork/elements")
def artwork_elements():
    return parse_artwork(config.SAMPLE_ARTWORK)


@app.get("/api/artwork/image")
def artwork_image() -> Response:
    return Response(render_png(str(config.SAMPLE_ARTWORK)), media_type="image/png",
                    headers={"Cache-Control": "max-age=3600"})


@app.get("/debug/elements", response_class=HTMLResponse)
def debug_elements() -> str:
    """Milestone 1 check: every parsed element's bbox drawn over the render."""
    art = parse_artwork(config.SAMPLE_ARTWORK)
    colors = {"text": "#2563eb", "graphic": "#16a34a", "barcode": "#dc2626", "image": "#9333ea"}
    rects = []
    for p in art.panels:
        x0, y0, x1, y1 = p.bbox
        rects.append(f'<rect x="{x0}" y="{y0}" width="{x1-x0}" height="{y1-y0}" fill="none" stroke="#f59e0b" stroke-dasharray="6 4"/>'
                     f'<text x="{x0+4}" y="{y0+12}" fill="#f59e0b" font-size="10">{p.id}</text>')
    for e in art.elements:
        x0, y0, x1, y1 = e.bbox
        c = "#ef4444" if e.hidden else colors[e.kind]
        rects.append(f'<g><title>{e.id}\n{(e.text or "").replace("<", "&lt;")}</title>'
                     f'<rect x="{x0}" y="{y0}" width="{x1-x0}" height="{y1-y0}" fill="{c}" fill-opacity="0.12" stroke="{c}" stroke-width="1"/></g>')
    rows = "".join(f"<tr><td>{e.id}</td><td>{e.panel}</td><td>{e.kind}</td><td>{'HIDDEN ' if e.hidden else ''}{(e.text or '')[:120]}</td></tr>" for e in art.elements)
    return f"""<!doctype html><html><head><title>Parser debug</title><style>
body{{font:13px system-ui;margin:16px;background:#fff;color:#111}} .wrap{{position:relative;width:100%;max-width:1400px}}
img,svg{{width:100%;display:block}} svg{{position:absolute;inset:0}} td{{padding:2px 8px;border-bottom:1px solid #eee}}
</style></head><body><h2>Parser debug: {len(art.elements)} elements, {len(art.dropped)} guide strings dropped</h2>
<div class="wrap"><img src="/api/artwork/image"><svg viewBox="0 0 {art.width} {art.height}">{''.join(rects)}</svg></div>
<table>{rows}</table></body></html>"""
