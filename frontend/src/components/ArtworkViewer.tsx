import { Eye, EyeOff, Maximize, Minus, Plus } from "lucide-react";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { Tip } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";
import type { BBox, ParsedArtwork } from "@/types";

export type OverlayColor = "red" | "amber" | "green" | "violet";
export interface Overlay {
  key: string;
  bbox: BBox;
  color: OverlayColor;
  label?: string;
  title?: string;
}

const STROKE: Record<OverlayColor, string> = {
  red: "#dc2626",
  amber: "#d97706",
  green: "#16a34a",
  violet: "#7c3aed",
};

interface Props {
  imageUrl: string;
  artwork: ParsedArtwork;
  overlays: Overlay[];
  selected: string | null;
  onSelect: (key: string) => void;
}

/**
 * The SVG overlay uses the PDF's own coordinate space (points, top-left origin),
 * so parser bboxes are drawn as-is. Zoom/pan is one CSS transform on the
 * wrapper, which keeps image and overlay locked together.
 */
export function ArtworkViewer({ imageUrl, artwork, overlays, selected, onSelect }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const [view, setView] = useState({ s: 0.5, x: 0, y: 0 });
  const [showAll, setShowAll] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const drag = useRef<{ x: number; y: number; vx: number; vy: number; moved: boolean } | null>(null);
  const W = artwork.width;
  const H = artwork.height;

  const fit = useCallback(() => {
    const el = box.current;
    if (!el) return;
    const s = Math.min(el.clientWidth / W, el.clientHeight / H) * 0.98;
    setView({ s, x: (el.clientWidth - W * s) / 2, y: (el.clientHeight - H * s) / 2 });
  }, [W, H]);

  useLayoutEffect(() => {
    fit();
    const ro = new ResizeObserver(() => fit());
    if (box.current) ro.observe(box.current);
    return () => ro.disconnect();
  }, [fit]);

  // fly to the selected bbox
  useEffect(() => {
    const el = box.current;
    const o = overlays.find((v) => v.key === selected);
    if (!el || !o) return;
    const [x0, y0, x1, y1] = o.bbox;
    const bw = Math.max(x1 - x0, 40);
    const bh = Math.max(y1 - y0, 40);
    const s = Math.min((el.clientWidth * 0.45) / bw, (el.clientHeight * 0.45) / bh, 3.2);
    const cx = (x0 + x1) / 2;
    const cy = (y0 + y1) / 2;
    setView({ s, x: el.clientWidth / 2 - cx * s, y: el.clientHeight / 2 - cy * s });
  }, [selected, overlays]);

  const zoomAt = (factor: number, px?: number, py?: number) => {
    const el = box.current;
    if (!el) return;
    const cx = px ?? el.clientWidth / 2;
    const cy = py ?? el.clientHeight / 2;
    setView((v) => {
      const s = Math.min(Math.max(v.s * factor, 0.15), 6);
      const k = s / v.s;
      return { s, x: cx - (cx - v.x) * k, y: cy - (cy - v.y) * k };
    });
  };

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      const r = el.getBoundingClientRect();
      zoomAt(Math.exp(-e.deltaY * 0.0015), e.clientX - r.left, e.clientY - r.top);
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, []);

  const sw = 1.6 / view.s; // constant on-screen stroke width
  const tagH = 11 / view.s;

  return (
    <div className="relative h-full w-full overflow-hidden bg-canvas select-none">
      <div
        ref={box}
        className={cn("absolute inset-0", drag.current ? "cursor-grabbing" : "cursor-grab")}
        onPointerDown={(e) => {
          (e.target as Element).setPointerCapture?.(e.pointerId);
          drag.current = { x: e.clientX, y: e.clientY, vx: view.x, vy: view.y, moved: false };
        }}
        onPointerMove={(e) => {
          const d = drag.current;
          if (!d) return;
          if (Math.abs(e.clientX - d.x) + Math.abs(e.clientY - d.y) > 3) d.moved = true;
          setView((v) => ({ ...v, x: d.vx + e.clientX - d.x, y: d.vy + e.clientY - d.y }));
        }}
        onPointerUp={() => {
          drag.current = null;
        }}
      >
        <div
          style={{ width: W, height: H, transform: `translate(${view.x}px, ${view.y}px) scale(${view.s})`, transformOrigin: "0 0" }}
          className="absolute left-0 top-0 shadow-xl"
        >
          <img
            src={imageUrl}
            alt="Carton artwork"
            draggable={false}
            onLoad={() => setLoaded(true)}
            className={cn("block h-full w-full bg-white transition-opacity", loaded ? "opacity-100" : "opacity-0")}
          />
          <svg viewBox={`0 0 ${W} ${H}`} className="absolute inset-0 h-full w-full">
            {showAll &&
              artwork.elements.map((e) => (
                <rect
                  key={e.id}
                  x={e.bbox[0]}
                  y={e.bbox[1]}
                  width={e.bbox[2] - e.bbox[0]}
                  height={e.bbox[3] - e.bbox[1]}
                  fill="#0ea5e9"
                  fillOpacity={0.06}
                  stroke="#0ea5e9"
                  strokeOpacity={0.6}
                  strokeWidth={sw * 0.6}
                  strokeDasharray={e.hidden ? `${4 / view.s}` : undefined}
                >
                  <title>{`${e.id}${e.hidden ? " (hidden layer)" : ""}\n${e.text ?? e.label}`}</title>
                </rect>
              ))}
            {overlays.map((o) => {
              const [x0, y0, x1, y1] = o.bbox;
              const sel = o.key === selected;
              const c = STROKE[o.color];
              return (
                <g
                  key={o.key}
                  className="cursor-pointer"
                  onPointerUp={(e) => {
                    if (drag.current?.moved) return;
                    e.stopPropagation();
                    onSelect(o.key);
                  }}
                >
                  <title>{o.title ?? o.key}</title>
                  <rect
                    x={x0 - 2 / view.s}
                    y={y0 - 2 / view.s}
                    width={x1 - x0 + 4 / view.s}
                    height={y1 - y0 + 4 / view.s}
                    rx={2 / view.s}
                    fill={c}
                    fillOpacity={sel ? 0.18 : 0.08}
                    stroke={c}
                    strokeWidth={sel ? sw * 1.8 : sw}
                    strokeDasharray={o.color === "green" ? `${5 / view.s} ${3 / view.s}` : undefined}
                    className={sel ? "bbox-selected" : undefined}
                  />
                  {o.label && (
                    <g transform={`translate(${x0 - 2 / view.s}, ${y0 - 2 / view.s - tagH})`}>
                      <rect width={(o.label.length * 6.4 + 8) / view.s} height={tagH} rx={2 / view.s} fill={c} />
                      <text x={4 / view.s} y={tagH * 0.78} fontSize={9 / view.s} fill="#fff" fontWeight={600} fontFamily="Inter, system-ui">
                        {o.label}
                      </text>
                    </g>
                  )}
                </g>
              );
            })}
          </svg>
        </div>
      </div>

      {!loaded && (
        <div className="absolute inset-0 grid place-items-center text-sm text-muted-foreground">Rendering artwork…</div>
      )}

      <div className="absolute right-3 top-3 flex flex-col gap-1 rounded-lg border bg-background/90 p-1 shadow-sm backdrop-blur">
        <Tip content="Zoom in" side="left">
          <Button size="icon" variant="ghost" onClick={() => zoomAt(1.3)} aria-label="Zoom in"><Plus /></Button>
        </Tip>
        <Tip content="Zoom out" side="left">
          <Button size="icon" variant="ghost" onClick={() => zoomAt(1 / 1.3)} aria-label="Zoom out"><Minus /></Button>
        </Tip>
        <Tip content="Fit to view" side="left">
          <Button size="icon" variant="ghost" onClick={fit} aria-label="Fit"><Maximize /></Button>
        </Tip>
        <Tip content={showAll ? "Hide parsed elements" : "Show every parsed element (what the parser found)"} side="left">
          <Button size="icon" variant={showAll ? "secondary" : "ghost"} onClick={() => setShowAll((v) => !v)} aria-label="Toggle elements">
            {showAll ? <EyeOff /> : <Eye />}
          </Button>
        </Tip>
      </div>

      <div className="absolute bottom-3 left-3 flex flex-wrap items-center gap-3 rounded-md border bg-background/90 px-2.5 py-1.5 text-[11px] text-muted-foreground shadow-sm backdrop-blur">
        <Legend color="red" label="Change" />
        <Legend color="amber" label="Needs review / conflict" />
        <Legend color="green" label="Do not change" dashed />
        <span className="hidden sm:inline">Scroll to zoom · drag to pan</span>
      </div>
    </div>
  );
}

function Legend({ color, label, dashed }: { color: OverlayColor; label: string; dashed?: boolean }) {
  return (
    <span className="flex items-center gap-1.5">
      <span className="inline-block size-2.5 rounded-sm border-2" style={{ borderColor: STROKE[color], borderStyle: dashed ? "dashed" : "solid" }} />
      {label}
    </span>
  );
}
