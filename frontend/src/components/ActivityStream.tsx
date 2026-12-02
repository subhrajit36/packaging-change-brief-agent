import {
  AlertTriangle, Brain, CheckCircle2, CircleHelp, FilePenLine, Loader2, Search, ShieldCheck, ShieldX, Swords, XCircle,
} from "lucide-react";
import { useEffect, useRef } from "react";

import { cn } from "@/lib/utils";
import type { AgentEvent, EventKind } from "@/types";

const ICON: Record<EventKind, { icon: typeof Brain; cls: string }> = {
  status: { icon: Loader2, cls: "text-muted-foreground" },
  thinking: { icon: Brain, cls: "text-sky-600" },
  tool: { icon: Search, cls: "text-muted-foreground" },
  row: { icon: FilePenLine, cls: "text-red-600" },
  conflict: { icon: Swords, cls: "text-amber-600" },
  question: { icon: CircleHelp, cls: "text-amber-600" },
  dnc: { icon: ShieldCheck, cls: "text-emerald-600" },
  rule: { icon: ShieldCheck, cls: "text-violet-600" },
  warning: { icon: AlertTriangle, cls: "text-amber-600" },
  error: { icon: XCircle, cls: "text-red-600" },
  done: { icon: CheckCircle2, cls: "text-emerald-600" },
};

interface Props {
  events: AgentEvent[];
  running: boolean;
  onPick: (ev: AgentEvent) => void;
}

export function ActivityStream({ events, running, onPick }: Props) {
  const end = useRef<HTMLDivElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const pinned = useRef(true);

  useEffect(() => {
    if (pinned.current) end.current?.scrollIntoView({ block: "end" });
  }, [events.length]);

  // DNC events are noisy (20+); collapse consecutive ones into one line
  const items: (AgentEvent | { kind: "dnc-group"; n: number; seq: number })[] = [];
  for (const ev of events) {
    const last = items[items.length - 1];
    if (ev.kind === "dnc" && last && "kind" in last && last.kind === "dnc-group") last.n++;
    else if (ev.kind === "dnc") items.push({ kind: "dnc-group", n: 1, seq: ev.seq });
    else items.push(ev);
  }

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center justify-between border-b px-3 py-2">
        <h2 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Agent activity</h2>
        {running ? (
          <span className="flex items-center gap-1.5 text-xs text-primary">
            <Loader2 className="size-3.5 animate-spin" /> working
          </span>
        ) : events.length ? (
          <span className="text-xs text-muted-foreground">{events.length} events</span>
        ) : null}
      </div>
      <div
        ref={scroller}
        className="min-h-0 flex-1 overflow-y-auto px-2 py-1.5 font-mono text-[11.5px] leading-relaxed"
        onScroll={(e) => {
          const t = e.currentTarget;
          pinned.current = t.scrollHeight - t.scrollTop - t.clientHeight < 40;
        }}
      >
        {!events.length && (
          <p className="px-1 py-6 text-center font-sans text-xs text-muted-foreground">
            The agent's steps will stream here: reading the email, locating elements, checking the content sheet.
          </p>
        )}
        {items.map((ev) => {
          if (ev.kind === "dnc-group") {
            const n = (ev as { n: number }).n;
            return (
              <div key={`g${ev.seq}`} className="fade-in flex gap-2 rounded px-1 py-0.5 text-emerald-700 dark:text-emerald-400">
                <ShieldCheck className="mt-0.5 size-3.5 shrink-0" />
                <span>Marked {n} element{n > 1 ? "s" : ""} as do-not-change</span>
              </div>
            );
          }
          const e = ev as AgentEvent;
          const { icon: Icon, cls } = ICON[e.kind];
          const clickable = !!(e.data && ("row_id" in e.data || "question_id" in e.data || "conflict_id" in e.data));
          const spin = e.kind === "status" && running && e.seq === events[events.length - 1]?.seq;
          return (
            <div
              key={e.seq}
              onClick={() => clickable && onPick(e)}
              className={cn(
                "fade-in flex gap-2 rounded px-1 py-0.5",
                clickable && "cursor-pointer hover:bg-muted",
                e.kind === "thinking" && "italic text-muted-foreground",
                e.kind === "rule" && "bg-violet-500/8 text-violet-800 dark:text-violet-300",
                e.kind === "error" && "bg-red-500/10 text-red-700 dark:text-red-300",
                e.kind === "warning" && "text-amber-800 dark:text-amber-300",
                e.kind === "done" && "font-semibold text-emerald-700 dark:text-emerald-400",
              )}
            >
              <Icon className={cn("mt-0.5 size-3.5 shrink-0", cls, spin && "animate-spin", e.kind === "status" && !spin && "animate-none")} />
              <span className="min-w-0 break-words">
                {e.kind === "rule" && <span className="mr-1 font-sans text-[10px] font-semibold uppercase">Safety net</span>}
                {e.message}
              </span>
            </div>
          );
        })}
        {running && (
          <div className="flex items-center gap-2 px-1 py-0.5 text-muted-foreground">
            <span className="inline-flex gap-0.5">
              <span className="size-1 animate-bounce rounded-full bg-current [animation-delay:-0.3s]" />
              <span className="size-1 animate-bounce rounded-full bg-current [animation-delay:-0.15s]" />
              <span className="size-1 animate-bounce rounded-full bg-current" />
            </span>
          </div>
        )}
        <div ref={end} />
        {events.some((e) => e.kind === "error") && !running && (
          <div className="mx-1 my-2 flex items-start gap-2 rounded-md border border-red-500/30 bg-red-500/5 p-2 font-sans text-xs text-red-700 dark:text-red-300">
            <ShieldX className="mt-0.5 size-4 shrink-0" />
            The model call failed, but the deterministic rules still produced a brief. Use Re-run to try the agent again.
          </div>
        )}
      </div>
    </div>
  );
}
