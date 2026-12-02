import { Bug, FileDown, FileSpreadsheet, ListChecks, Moon, Plus, RefreshCw, ShieldCheck, Sun } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { api } from "@/api";
import { ActivityStream } from "@/components/ActivityStream";
import { ArtworkViewer, type Overlay } from "@/components/ArtworkViewer";
import { BriefTable } from "@/components/BriefTable";
import { DebugPanel } from "@/components/DebugPanel";
import { DncList } from "@/components/DncList";
import { QuestionsPanel } from "@/components/QuestionsPanel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Tip, TooltipProvider } from "@/components/ui/tooltip";
import { Logo, Upload } from "@/components/Upload";
import type { AgentEvent, ParsedArtwork, RowStatus, SessionState } from "@/types";

function useHashRoute(): [string | null, (id: string | null) => void] {
  const read = () => window.location.hash.match(/^#\/s\/([\w-]+)/)?.[1] ?? null;
  const [id, setId] = useState(read);
  useEffect(() => {
    const f = () => setId(read());
    window.addEventListener("hashchange", f);
    return () => window.removeEventListener("hashchange", f);
  }, []);
  return [id, (v) => (window.location.hash = v ? `#/s/${v}` : "")];
}

function useTheme(): [boolean, () => void] {
  const [dark, setDark] = useState(() => {
    try {
      const v = localStorage.getItem("theme");
      if (v) return v === "dark";
    } catch {
      /* storage unavailable */
    }
    return window.matchMedia?.("(prefers-color-scheme: dark)").matches ?? false;
  });
  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
    try {
      localStorage.setItem("theme", dark ? "dark" : "light");
    } catch {
      /* ignore */
    }
  }, [dark]);
  return [dark, () => setDark((d) => !d)];
}

export default function App() {
  const [sid, setSid] = useHashRoute();
  const [dark, toggleDark] = useTheme();
  return (
    <TooltipProvider>
      {sid ? (
        <Workspace key={sid} sid={sid} onNew={() => setSid(null)} dark={dark} toggleDark={toggleDark} />
      ) : (
        <Upload onCreated={setSid} />
      )}
    </TooltipProvider>
  );
}

function Workspace({ sid, onNew, dark, toggleDark }: { sid: string; onNew: () => void; dark: boolean; toggleDark: () => void }) {
  const [s, setS] = useState<SessionState | null>(null);
  const [art, setArt] = useState<ParsedArtwork | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [focusedQ, setFocusedQ] = useState<string | null>(null);
  const [tab, setTab] = useState("brief");
  const [health, setHealth] = useState<{ provider: string; model: string | null } | null>(null);
  const es = useRef<EventSource | null>(null);
  const refetchTimer = useRef<number | null>(null);

  const refetch = useCallback(async () => {
    try {
      const next = await api.session(sid);
      setS((prev) => (prev && prev.events.length > next.events.length ? { ...next, events: prev.events } : next));
    } catch (e) {
      setErr(String(e));
    }
  }, [sid]);

  const scheduleRefetch = useCallback(() => {
    if (refetchTimer.current) return;
    refetchTimer.current = window.setTimeout(() => {
      refetchTimer.current = null;
      void refetch();
    }, 500);
  }, [refetch]);

  /** Open the SSE stream. start=true only for a user-initiated run; reconnects never start a new run. */
  const connect = useCallback(
    (start: boolean, cursor: number) => {
      es.current?.close();
      const src = new EventSource(api.runUrl(sid, cursor).replace("start=1", `start=${start ? 1 : 0}`));
      es.current = src;
      let seen = cursor;
      setS((p) => (p ? { ...p, running: true } : p));
      src.addEventListener("agent", (m) => {
        const ev = JSON.parse((m as MessageEvent).data) as AgentEvent;
        seen = Math.max(seen, ev.seq);
        setS((p) => (p && !p.events.some((x) => x.seq === ev.seq) ? { ...p, events: [...p.events, ev] } : p));
        if (ev.kind !== "tool" && ev.kind !== "thinking") scheduleRefetch();
      });
      src.addEventListener("end", () => {
        src.close();
        void refetch();
      });
      src.onerror = () => {
        src.close();
        window.setTimeout(async () => {
          const st = await api.session(sid).catch(() => null);
          if (st?.running) connect(false, seen);
          else void refetch();
        }, 1500);
      };
    },
    [sid, refetch, scheduleRefetch],
  );

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const [st, a, h] = await Promise.all([api.session(sid), api.artwork(sid), api.health().catch(() => null)]);
        if (!alive) return;
        setS(st);
        setArt(a);
        setHealth(h);
        if (st.running) connect(false, st.events.length);
        else if (st.run_count === 0) connect(true, 0);
      } catch (e) {
        setErr(e instanceof Error ? e.message : String(e));
      }
    })();
    return () => {
      alive = false;
      es.current?.close();
    };
  }, [sid, connect]);

  const act = async (p: Promise<SessionState>) => {
    try {
      const next = await p;
      setS((prev) => (prev ? { ...next, events: prev.events.length > next.events.length ? prev.events : next.events } : next));
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  };

  const rerun = () => s && connect(true, s.events.length);

  const overlays: Overlay[] = useMemo(() => {
    if (!s) return [];
    const out: Overlay[] = [];
    for (const d of s.do_not_change)
      if (d.bbox) out.push({ key: `dnc:${d.element_id}`, bbox: d.bbox, color: "green", title: `Do not change: ${d.element}` });
    for (const r of s.rows) {
      if (!r.bbox || r.status === "rejected" || r.element_id.startsWith("sheet.")) continue;
      const amber = r.status === "needs_review" || r.verification === "UNVERIFIED" || r.warnings.length > 0;
      out.push({ key: r.id, bbox: r.bbox, color: amber ? "amber" : "red", label: r.id, title: `${r.id} ${r.element}: ${r.current_value} → ${r.new_value}` });
    }
    if (selected?.startsWith("el:") && art) {
      const e = art.elements.find((x) => x.id === selected.slice(3));
      if (e) out.push({ key: selected, bbox: e.bbox, color: "violet", label: e.id, title: e.text ?? e.label });
    }
    return out;
  }, [s, selected, art]);

  const selectFromArtwork = (key: string) => {
    setSelected(key);
    if (key.startsWith("dnc:")) setTab("dnc");
    else if (!key.startsWith("el:")) setTab("brief");
  };

  const pickEvent = (ev: AgentEvent) => {
    const d = ev.data ?? {};
    if (typeof d.row_id === "string") {
      setSelected(d.row_id);
      setTab("brief");
    }
    const q = (d.question_id ?? d.conflict_id) as string | undefined;
    if (q) {
      setFocusedQ(q);
      document.getElementById(`qc-${q}`)?.scrollIntoView({ block: "center", behavior: "smooth" });
    }
  };

  const evidence = (eid: string) => {
    const row = s?.rows.find((r) => r.element_id === eid && r.bbox);
    if (row) return setSelected(row.id);
    if (s?.do_not_change.some((d) => d.element_id === eid)) return setSelected(`dnc:${eid}`);
    const panel = art?.panels.find((p) => p.id === eid);
    if (panel && art) {
      setSelected(`el:${eid}`);
      return;
    }
    setSelected(`el:${eid}`);
  };

  if (err && !s)
    return (
      <div className="grid h-full place-items-center p-6 text-center">
        <div>
          <p className="mb-3 text-sm text-red-600">{err}</p>
          <Button variant="outline" onClick={onNew}>Start a new brief</Button>
        </div>
      </div>
    );
  if (!s || !art) return <div className="grid h-full place-items-center text-sm text-muted-foreground">Loading…</div>;

  const accepted = s.rows.filter((r) => r.status === "accepted").length;
  const toReview = s.rows.filter((r) => r.status === "pending" || r.status === "needs_review").length;
  const openBlocking =
    s.questions.filter((q) => q.blocking && !q.answer).length + s.conflicts.filter((c) => c.severity === "blocking" && !c.resolution).length;
  const replay = s.provider === "replay";

  return (
    <div className="flex h-full flex-col">
      <header className="flex h-12 shrink-0 items-center gap-3 border-b bg-background px-3">
        <button onClick={onNew} className="flex items-center gap-1.5 text-sm font-semibold text-primary">
          <Logo /> ArtBrief
        </button>
        <span className="hidden text-sm text-muted-foreground sm:inline">Berry Crunch · US carton</span>
        <Tip content={replay ? "Offline replay of a recorded transcript; validator and rules run live" : `Amazon Ergo on Bedrock${health?.model ? `: ${health.model}` : ""}`}>
          <Badge variant={replay ? "amber" : "violet"}>{replay ? "Offline replay" : "Amazon Ergo"}</Badge>
        </Tip>
        <div className="ml-auto flex items-center gap-1.5">
          <div className="mr-2 hidden items-center gap-3 text-xs text-muted-foreground lg:flex">
            <span><b className="text-foreground">{accepted}</b>/{s.rows.length} accepted</span>
            {toReview > 0 && <span><b className="text-amber-600">{toReview}</b> to review</span>}
            {openBlocking > 0 && <span><b className="text-red-600">{openBlocking}</b> blocking</span>}
          </div>
          <Tip content="Run the agent again with your answers and decisions">
            <Button size="sm" variant="outline" disabled={s.running} onClick={rerun}>
              <RefreshCw className={s.running ? "animate-spin" : ""} /> <span className="hidden sm:inline">Re-run</span>
            </Button>
          </Tip>
          <Tip content={openBlocking || toReview ? `Exports accepted rows only. ${toReview} unreviewed rows and ${openBlocking} blocking items will be listed as open items.` : "Brief with annotated artwork"}>
            <Button size="sm" asChild>
              <a href={api.exportUrl(sid, "pdf")}><FileDown /> PDF</a>
            </Button>
          </Tip>
          <Tip content="Spreadsheet with every row and its status">
            <Button size="sm" variant="outline" asChild>
              <a href={api.exportUrl(sid, "xlsx")}><FileSpreadsheet /> <span className="hidden sm:inline">XLSX</span></a>
            </Button>
          </Tip>
          <Tip content="New brief">
            <Button size="icon" variant="ghost" onClick={onNew} aria-label="New brief"><Plus /></Button>
          </Tip>
          <Button size="icon" variant="ghost" onClick={toggleDark} aria-label="Toggle theme">{dark ? <Sun /> : <Moon />}</Button>
        </div>
      </header>

      {err && (
        <div className="flex items-center justify-between bg-red-500/10 px-3 py-1.5 text-xs text-red-700 dark:text-red-300">
          {err}
          <button onClick={() => setErr(null)} className="underline">dismiss</button>
        </div>
      )}

      <div className="grid min-h-0 flex-1 grid-cols-1 content-start overflow-y-auto lg:content-stretch lg:grid-cols-[minmax(0,1fr)_400px] lg:overflow-hidden">
        <div className="flex min-w-0 flex-col lg:min-h-0 lg:border-r">
          <div className="h-[48vh] shrink-0 border-b lg:h-[47%]">
            <ArtworkViewer imageUrl={api.imageUrl(sid)} artwork={art} overlays={overlays} selected={selected} onSelect={selectFromArtwork} />
          </div>
          {/* below lg the page scrolls, so every pane needs an explicit height for its own scroller */}
          <Tabs value={tab} onValueChange={setTab} className="flex h-[78vh] flex-col lg:h-auto lg:min-h-0 lg:flex-1">
            <div className="flex items-center justify-between border-b px-3 py-1.5">
              <TabsList>
                <TabsTrigger value="brief"><ListChecks className="size-3.5" />Brief <span className="opacity-60">{s.rows.length}</span></TabsTrigger>
                <TabsTrigger value="dnc"><ShieldCheck className="size-3.5" />Do not change <span className="opacity-60">{s.do_not_change.length}</span></TabsTrigger>
                <TabsTrigger value="debug"><Bug className="size-3.5" />Debug</TabsTrigger>
              </TabsList>
              {s.agent_summary && <p className="hidden truncate pl-3 text-xs text-muted-foreground xl:block" title={s.agent_summary}>Agent: {s.agent_summary}</p>}
            </div>
            <TabsContent value="brief" className="min-h-0 flex-1">
              <BriefTable
                rows={s.rows}
                selected={selected}
                onSelect={setSelected}
                disabled={s.running}
                onPatch={(id, patch: { status?: RowStatus; new_value?: string }) => act(api.patchRow(sid, id, patch))}
                onAcceptAll={() => act(api.acceptAll(sid))}
              />
            </TabsContent>
            <TabsContent value="dnc" className="min-h-0 flex-1">
              <DncList
                items={s.do_not_change}
                selected={selected}
                onSelect={(eid) => setSelected(`dnc:${eid}`)}
                onRemove={(eid) => act(api.removeDnc(sid, eid))}
                disabled={s.running}
              />
            </TabsContent>
            <TabsContent value="debug" className="min-h-0 flex-1">
              <DebugPanel s={s} />
            </TabsContent>
          </Tabs>
        </div>
        <aside className="flex min-h-0 flex-col border-t lg:border-t-0">
          <div className="h-[340px] shrink-0 border-b lg:h-[40%]">
            <ActivityStream events={s.events} running={s.running} onPick={pickEvent} />
          </div>
          <div className="h-[80vh] lg:h-auto lg:min-h-0 lg:flex-1">
            <QuestionsPanel
              questions={s.questions}
              conflicts={s.conflicts}
              running={s.running}
              focused={focusedQ}
              onEvidence={evidence}
              onSubmit={async (answers) => {
                await act(api.answers(sid, answers));
                connect(true, s.events.length);
              }}
            />
          </div>
        </aside>
      </div>
    </div>
  );
}
