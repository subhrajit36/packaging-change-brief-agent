"""FastAPI app: /api/* plus the built React app as static files."""
from __future__ import annotations

import asyncio
import json
import shutil
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import config, store
from .agent import run_agent
from .brief import add_dnc, upsert_row
from .context import Context
from .export import build_pdf, build_xlsx
from .models import SessionState
from .parser import parse_artwork, render_png
from .validator import verify_row

app = FastAPI(title="ArtBrief")


def _get(sid: str) -> SessionState:
    st = store.load(sid)
    if not st:
        raise HTTPException(404, "Session not found")
    return st


def _ctx(st: SessionState) -> Context:
    return Context.load(st.artwork_path, st.spec_path, st.email)


# ---------------------------------------------------------------- misc
@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "provider": config.LLM_PROVIDER, "model": config.ERGO_MODEL_ID or None, "region": config.AWS_REGION}


@app.get("/api/sample")
def sample() -> dict:
    return {"email": config.SAMPLE_EMAIL.read_text(encoding="utf-8"), "artwork": config.SAMPLE_ARTWORK.name,
            "spec": config.SAMPLE_SPEC.name}


@app.get("/api/sample/{name}")
def sample_file(name: str) -> FileResponse:
    files = {"artwork.pdf": config.SAMPLE_ARTWORK, "content_sheet.xlsx": config.SAMPLE_SPEC}
    if name not in files:
        raise HTTPException(404)
    return FileResponse(files[name], filename=name)


# ---------------------------------------------------------------- sessions
@app.post("/api/sessions")
async def create_session(email: str = Form(""), artwork: UploadFile | None = File(None),
                         spec: UploadFile | None = File(None), provider: str = Form("")) -> dict:
    sid = uuid.uuid4().hex[:10]
    d = config.UPLOAD_DIR / sid
    d.mkdir(parents=True, exist_ok=True)

    def save(up: UploadFile | None, default: Path, name: str, exts: tuple[str, ...]) -> str:
        if up is None or not up.filename:
            return str(default)
        if not up.filename.lower().endswith(exts):
            raise HTTPException(400, f"{name} must be one of {exts}")
        p = d / name
        with p.open("wb") as f:
            shutil.copyfileobj(up.file, f)
        return str(p)

    art = save(artwork, config.SAMPLE_ARTWORK, "artwork.pdf", (".pdf",))
    sp = save(spec, config.SAMPLE_SPEC, "content_sheet.xlsx", (".xlsx",))
    try:
        parse_artwork(art)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"Could not read the artwork PDF: {e}") from e
    st = SessionState(id=sid, created_at=datetime.now(timezone.utc).isoformat(),
                      email=email.strip() or config.SAMPLE_EMAIL.read_text(encoding="utf-8"),
                      artwork_path=art, spec_path=sp, provider=provider or config.LLM_PROVIDER)
    store.save(st)
    return {"id": sid}


@app.get("/api/sessions")
def list_sessions() -> list[dict]:
    return store.recent()


@app.get("/api/sessions/{sid}")
def get_session(sid: str) -> SessionState:
    return _get(sid)


@app.get("/api/sessions/{sid}/artwork")
def session_artwork(sid: str):
    return parse_artwork(_get(sid).artwork_path)


@app.get("/api/sessions/{sid}/image")
def session_image(sid: str) -> Response:
    return Response(render_png(_get(sid).artwork_path), media_type="image/png", headers={"Cache-Control": "max-age=3600"})


@app.get("/api/sessions/{sid}/spec")
def session_spec(sid: str):
    return _ctx(_get(sid)).spec


# ---------------------------------------------------------------- run (SSE)
def _start_run(st: SessionState) -> None:
    store.LIVE[st.id] = st
    st.running = True

    def work() -> None:
        try:
            run_agent(st)
        finally:
            st.running = False
            store.save(st)
            store.LIVE.pop(st.id, None)

    threading.Thread(target=work, daemon=True, name=f"agent-{st.id}").start()


@app.get("/api/sessions/{sid}/run")
async def run(sid: str, request: Request, start: int = 1, cursor: int = 0) -> StreamingResponse:
    """Server-Sent Events. start=1 starts a run if none is in progress; cursor = events already seen."""
    st = _get(sid)
    if start and not st.running:
        _start_run(st)

    async def gen():
        i = cursor
        yield "retry: 2000\n\n"
        while True:
            if await request.is_disconnected():
                return
            evs = st.events[i:]
            for ev in evs:
                i += 1
                yield f"id: {i}\nevent: agent\ndata: {ev.model_dump_json()}\n\n"
            if not st.running and i >= len(st.events):
                yield f"event: end\ndata: {json.dumps({'run_count': st.run_count})}\n\n"
                return
            await asyncio.sleep(0.15)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---------------------------------------------------------------- user actions
class Answers(BaseModel):
    answers: dict[str, str]  # {"Q1": "...", "C2": "..."}; empty string clears


@app.post("/api/sessions/{sid}/answers")
def answer(sid: str, body: Answers) -> SessionState:
    st = _get(sid)
    if st.running:
        raise HTTPException(409, "The agent is running; wait for it to finish.")
    for k, v in body.answers.items():
        for q in st.questions:
            if q.id == k:
                q.answer = v.strip() or None
        for c in st.conflicts:
            if c.id == k:
                c.resolution = v.strip() or None
    store.save(st)
    return st


class RowPatch(BaseModel):
    status: str | None = None
    new_value: str | None = None
    element_id: str | None = None
    current_value: str | None = None


@app.patch("/api/sessions/{sid}/rows/{rid}")
def patch_row(sid: str, rid: str, body: RowPatch) -> SessionState:
    st = _get(sid)
    ctx = _ctx(st)
    r = next((x for x in st.rows if x.id == rid), None)
    if not r:
        raise HTTPException(404, "Row not found")
    if body.new_value is not None and body.new_value != r.new_value:
        r.new_value, r.edited = body.new_value, True
        if "edited by user" not in r.source:
            r.source += " (edited by user)"
    if body.element_id is not None:
        r.element_id, r.edited = body.element_id, True
    if body.current_value is not None:
        r.current_value, r.edited = body.current_value, True
    if body.status in ("pending", "needs_review", "accepted", "rejected"):
        r.status = body.status  # type: ignore[assignment]
    prev = r.status
    verify_row(r, ctx, st)
    r.status = prev  # the user's decision wins over the validator's default
    if r.status == "rejected":  # a rejected element may belong on the do-not-change list; leave that to the user
        pass
    store.save(st)
    return st


class NewRow(BaseModel):
    element_id: str
    current_value: str
    new_value: str
    reason: str


@app.post("/api/sessions/{sid}/rows")
def add_row(sid: str, body: NewRow) -> SessionState:
    st = _get(sid)
    row, _ = upsert_row(st, _ctx(st), element_id=body.element_id, current_value=body.current_value,
                        new_value=body.new_value, reason=body.reason, source="Added by user", origin="user",
                        confidence="high")
    row.status, row.edited = "accepted", True
    st.do_not_change = [d for d in st.do_not_change if d.element_id != body.element_id]
    store.save(st)
    return st


@app.post("/api/sessions/{sid}/rows/accept_all")
def accept_all(sid: str) -> SessionState:
    """Accept every pending row that is verified and has no warnings. Needs-review rows stay for a human."""
    st = _get(sid)
    for r in st.rows:
        if r.status == "pending" and r.verification != "UNVERIFIED" and not r.warnings:
            r.status = "accepted"
    store.save(st)
    return st


class DncBody(BaseModel):
    element_id: str
    reason: str = "Marked by user"


@app.post("/api/sessions/{sid}/dnc")
def add_dnc_ep(sid: str, body: DncBody) -> SessionState:
    st = _get(sid)
    add_dnc(st, _ctx(st), body.element_id, body.reason, origin="user")
    store.save(st)
    return st


@app.delete("/api/sessions/{sid}/dnc/{element_id}")
def del_dnc(sid: str, element_id: str) -> SessionState:
    st = _get(sid)
    st.do_not_change = [d for d in st.do_not_change if d.element_id != element_id]
    store.save(st)
    return st


@app.post("/api/sessions/{sid}/finalise")
def finalise(sid: str) -> SessionState:
    st = _get(sid)
    st.finalised = True
    store.save(st)
    return st


# ---------------------------------------------------------------- export
@app.get("/api/sessions/{sid}/export.pdf")
def export_pdf(sid: str) -> Response:
    return Response(build_pdf(_get(sid)), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="artbrief-{sid}.pdf"'})


@app.get("/api/sessions/{sid}/export.xlsx")
def export_xlsx(sid: str) -> Response:
    return Response(build_xlsx(_get(sid)),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="artbrief-{sid}.xlsx"'})


# ---------------------------------------------------------------- debug + static
@app.get("/api/artwork/elements")
def artwork_elements():
    return parse_artwork(config.SAMPLE_ARTWORK)


@app.get("/api/artwork/image")
def artwork_image() -> Response:
    return Response(render_png(str(config.SAMPLE_ARTWORK)), media_type="image/png")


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


if config.STATIC_DIR.exists():
    app.mount("/assets", StaticFiles(directory=config.STATIC_DIR / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        f = config.STATIC_DIR / path
        if path and f.is_file():
            return FileResponse(f)
        return FileResponse(config.STATIC_DIR / "index.html")
