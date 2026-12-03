"""Record a captioned < 2 min demo video of the real UI with Playwright (dev tool, not shipped).

    venv/Scripts/python scripts/record_demo.py http://127.0.0.1:8000 var/demo [--replay-note]

Dev-only dependencies: pip install playwright==1.52.0 imageio-ffmpeg; python -m playwright install chromium

Drives the app the way a user would (fake cursor + on-screen captions), then converts the
Playwright .webm to H.264 .mp4 with the ffmpeg bundled in imageio-ffmpeg.
--replay-note shows the "offline replay" disclosure on the title card; always pass it when
the server runs with LLM_PROVIDER=replay, so a replayed run is never passed off as live.
"""
from __future__ import annotations

import base64
import re
import subprocess
import sys
from pathlib import Path

import fitz  # PyMuPDF
from playwright.sync_api import Locator, Page, sync_playwright

base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
out = Path(sys.argv[2] if len(sys.argv) > 2 else "var/demo").resolve()
replay_note = "--replay-note" in sys.argv
out.mkdir(parents=True, exist_ok=True)
W, H = 1440, 900

OVERLAY_JS = r"""
(() => {
  // check the DOM, not a window flag: page.set_content() keeps the window but replaces the document
  if (document.getElementById('__cap')) return;
  const st = document.createElement('style');
  st.textContent = `
  #__cap{position:fixed;left:50%;bottom:26px;transform:translateX(-50%);max-width:1180px;width:max-content;
    background:rgba(15,15,26,.9);color:#fff;font:600 21px/1.35 'Segoe UI',system-ui,sans-serif;padding:13px 24px;
    border-radius:12px;z-index:2147483647;box-shadow:0 10px 30px rgba(0,0,0,.35);text-align:center;
    transition:opacity .25s;pointer-events:none}
  #__cap small{display:block;font-weight:400;font-size:16px;opacity:.85;margin-top:3px}
  #__cur{position:fixed;width:24px;height:24px;margin:-12px 0 0 -12px;border-radius:50%;left:-60px;top:-60px;
    background:rgba(124,58,237,.30);border:2px solid #7c3aed;z-index:2147483647;pointer-events:none;transition:transform .12s}
  #__cur.down{transform:scale(.65);background:rgba(124,58,237,.75)}
  #__card{position:fixed;inset:0;background:#0f0f1a;color:#fff;z-index:2147483646;display:flex;flex-direction:column;
    align-items:center;justify-content:center;font-family:'Segoe UI',system-ui,sans-serif;text-align:center;padding:60px;
    transition:opacity .45s}`;
  document.head.appendChild(st);
  const cap = document.createElement('div'); cap.id = '__cap'; cap.style.opacity = 0; document.body.appendChild(cap);
  const cur = document.createElement('div'); cur.id = '__cur'; document.body.appendChild(cur);
  addEventListener('mousemove', e => { cur.style.left = e.clientX + 'px'; cur.style.top = e.clientY + 'px'; }, true);
  addEventListener('mousedown', () => cur.classList.add('down'), true);
  addEventListener('mouseup', () => cur.classList.remove('down'), true);
  window.__cap = h => { if (!h) { cap.style.opacity = 0; return; } cap.innerHTML = h; cap.style.opacity = 1; };
  window.__card = h => {
    let c = document.getElementById('__card');
    if (!h) { if (c) { c.style.opacity = 0; setTimeout(() => c.remove(), 450); } return; }
    if (!c) { c = document.createElement('div'); c.id = '__card'; document.body.appendChild(c); }
    c.innerHTML = h; c.style.opacity = 1;
  };
})()
"""

TITLE = """
<div style="font-size:60px;font-weight:800;letter-spacing:-1px">ArtBrief</div>
<div style="font-size:27px;opacity:.92;margin-top:10px">Packaging change-request email &rarr; verified designer revision brief</div>
<div style="font-size:18px;opacity:.6;margin-top:8px">Esko AIForge Hackathon &middot; Problem 1</div>
""" + ("""
<div style="margin-top:42px;max-width:940px;font-size:18px;line-height:1.5;background:#2a1f05;color:#fcd34d;
  border:1px solid #92400e;border-radius:10px;padding:14px 22px">
  Recorded in <b>offline replay mode</b>: our AWS account is on the Free plan, which blocks Amazon Bedrock calls.
  The agent's turns are replayed from a scripted transcript. Parsing, validation, safety-net rules, Q&amp;A and export
  all run live.</div>""" if replay_note else "")

END = """
<div style="font-size:40px;font-weight:800">The AI proposes &middot; deterministic code verifies &middot; a person decides.</div>
<div style="font-size:22px;opacity:.75;margin-top:18px">ArtBrief &middot; Amazon Ergo on Bedrock &middot; FastAPI &middot; React &middot; PyMuPDF</div>
"""


def overlay(pg: Page) -> None:
    pg.evaluate(OVERLAY_JS)


def cap(pg: Page, title: str, sub: str = "", hold: int = 0) -> None:
    overlay(pg)
    pg.evaluate("h => window.__cap(h)", f"{title}<small>{sub}</small>" if sub else title)
    if hold:
        pg.wait_for_timeout(hold)


def card(pg: Page, html: str | None) -> None:
    overlay(pg)
    pg.evaluate("h => window.__card(h)", html)


def glide(pg: Page, loc: Locator, pause: int = 250) -> tuple[float, float]:
    loc.scroll_into_view_if_needed()
    bb = loc.bounding_box()
    assert bb, f"not visible: {loc}"
    x, y = bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2
    pg.mouse.move(x, y, steps=18)
    pg.wait_for_timeout(pause)
    return x, y


def click(pg: Page, loc: Locator, pause: int = 250) -> None:
    glide(pg, loc, pause)
    loc.click()


def main() -> None:
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(viewport={"width": W, "height": H}, record_video_dir=str(out / "raw"),
                            record_video_size={"width": W, "height": H})
        pg = ctx.new_page()
        pg.goto(base)
        pg.wait_for_selector("text=Use sample")
        card(pg, TITLE)
        pg.wait_for_timeout(7000 if replay_note else 4000)
        card(pg, None)

        # 1. inputs
        cap(pg, "1 &middot; Three inputs: the change-request email, the current artwork PDF and the content sheet")
        click(pg, pg.get_by_role("button", name="Use sample"))
        pg.wait_for_timeout(3500)

        # 2. run
        click(pg, pg.get_by_role("button", name="Analyse"))
        cap(pg, "2 &middot; The agent sees the artwork only through tools: every element it cites comes from the PDF parser",
            "Each proposed change is checked against the real PDF text the moment it is made")
        pg.wait_for_selector("text=Done:", timeout=90000)
        pg.wait_for_timeout(2500)

        # 3. safety net
        sn = pg.get_by_text("Safety net added what the agent missed").first
        if sn.count():
            glide(pg, sn)
        cap(pg, "3 &middot; Deterministic safety-net rules add everything the agent missed, each one labelled",
            "Net quantity, servings, added sugars, artwork-vs-sheet mismatches, a hidden EU nutrition layer&hellip;", 5500)

        # 4. wrong AI output caught
        click(pg, pg.locator("tr#row-R3"))
        cap(pg, "4 &middot; Wrong AI output caught: the agent carried honey's 1% over to date syrup",
            "The validator flags the invented percentage, so the row stays &lsquo;needs review&rsquo; until a person decides", 6000)

        # 5. verified + located + copy fit
        click(pg, pg.locator("tr#row-R4"))
        cap(pg, "5 &middot; Every row is verified verbatim against the artwork and located on the dieline",
            "Copy-fit check: the new tagline re-wraps at the same 13.7 pt and still fits", 5000)

        # 6. questions
        cap(pg, "6 &middot; When it isn't sure, it asks instead of guessing")
        q = pg.locator("#qc-C2")
        click(pg, q.get_by_role("button", name=re.compile("bottom 30% of the front panel")))
        pg.wait_for_timeout(600)
        q3 = pg.locator("#qc-Q3")
        inp = q3.locator("input, textarea").first
        click(pg, inp)
        inp.type("2%", delay=140)
        pg.wait_for_timeout(500)
        q1 = pg.locator("#qc-Q1")
        click(pg, q1.get_by_role("button", name=re.compile("85 g")))
        pg.wait_for_timeout(500)
        click(pg, pg.get_by_role("button", name=re.compile(r"Submit \d+ answers?")))
        cap(pg, "Answers flow back in: TBD rows are filled and your decisions stay locked",
            "Front panel gets NET WT 21.1 OZ (1 LB 5.1 OZ) 600g, computed in code per 21 CFR 101.105, never by the model")
        pg.wait_for_function("document.body.innerText.split('Done:').length > 2", timeout=90000)
        pg.wait_for_timeout(1500)
        r17 = pg.locator("tr#row-R17")
        if r17.count():
            click(pg, r17)
        pg.wait_for_timeout(4000)

        # 7. human decides
        cap(pg, "7 &middot; A person decides every row: accept, edit or reject",
            "One-click bulk accept only takes rows that are verified and warning-free")
        r1 = pg.locator("tr#row-R1")
        click(pg, r1.get_by_role("button", name="Accept"))
        pg.wait_for_timeout(900)
        r9 = pg.locator("tr#row-R9")
        click(pg, r9.get_by_role("button", name="Edit"))
        ta = r9.locator("textarea")
        ta.fill("")
        ta.type("DF-BERRY-600G-US (confirm with label management)", delay=35)
        click(pg, r9.get_by_role("button", name="Save & accept"))
        pg.wait_for_timeout(900)
        click(pg, pg.get_by_role("button", name=re.compile(r"Accept \d+ safe row")))
        pg.wait_for_timeout(2500)

        # 8. do not change
        click(pg, pg.get_by_role("tab", name=re.compile("Do not change")))
        cap(pg, "8 &middot; Do-not-change list: logos, certifications and the allergen statement are protected", "", 4000)

        # 9. debug
        click(pg, pg.get_by_role("tab", name="Debug"))
        cap(pg, "9 &middot; Every model call and tool call is logged: latency, tokens, cost",
            "In this replay the token figures come from the scripted transcript", 4500)

        # 10. export
        sid = re.search(r"#/s/([^/?]+)", pg.url).group(1)
        glide(pg, pg.get_by_role("link", name="PDF"), pause=900)  # hover only: the real click just downloads
        pdf = pg.request.get(f"{base}/api/sessions/{sid}/export.pdf").body()
        (out / "artbrief-export.pdf").write_bytes(pdf)
        doc = fitz.open(stream=pdf, filetype="pdf")
        imgs = "".join(
            f'<img src="data:image/png;base64,{base64.b64encode(doc[i].get_pixmap(dpi=110).tobytes("png")).decode()}" '
            'style="width:690px;height:auto;box-shadow:0 10px 40px rgba(0,0,0,.45);border-radius:4px;background:#fff">'
            for i in range(min(2, len(doc))))  # landscape A4 pages, two side by side
        pg.set_content(f'<html><body style="margin:0;background:#1c1c2b;height:100vh;display:flex;gap:20px;'
                       f'align-items:center;justify-content:center;padding-bottom:90px;box-sizing:border-box">{imgs}</body></html>')
        cap(pg, "10 &middot; Export: the designer's brief as PDF and XLSX",
            "Accepted rows, the annotated artwork, the do-not-change list and the open items", 6000)

        pg.evaluate("() => window.__cap(null)")
        card(pg, END.replace("Amazon Ergo on Bedrock", "built for Amazon Ergo on Bedrock") if replay_note else END)
        pg.wait_for_timeout(4500)
        video = pg.video.path() if pg.video else None
        ctx.close()
        b.close()

    if not video:
        sys.exit("no video recorded")
    import imageio_ffmpeg

    ff = imageio_ffmpeg.get_ffmpeg_exe()
    mp4 = out / "artbrief-demo.mp4"
    subprocess.run([ff, "-y", "-loglevel", "error", "-ss", "0.6", "-i", str(video), "-c:v", "libx264", "-preset", "slow",
                    "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(mp4)], check=True)
    frames, secs = imageio_ffmpeg.count_frames_and_secs(str(mp4))
    print(f"video: {mp4}  ({secs:.1f}s, {frames} frames)")


if __name__ == "__main__":
    main()
