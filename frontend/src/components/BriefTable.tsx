import { AlertTriangle, Check, CheckCheck, Pencil, RotateCcw, X } from "lucide-react";
import { useEffect, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Tip } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";
import type { BriefRow, RowStatus } from "@/types";

import { ConfidenceDots, OriginBadge, VerifyBadge } from "./badges";

type Filter = "all" | "review" | "accepted" | "rejected";

interface Props {
  rows: BriefRow[];
  selected: string | null;
  onSelect: (rowId: string) => void;
  onPatch: (rowId: string, patch: { status?: RowStatus; new_value?: string }) => Promise<void>;
  onAcceptAll: () => Promise<void>;
  disabled: boolean;
}

export function BriefTable({ rows, selected, onSelect, onPatch, onAcceptAll, disabled }: Props) {
  const [filter, setFilter] = useState<Filter>("all");
  const [edit, setEdit] = useState<{ id: string; value: string } | null>(null);

  useEffect(() => {
    if (selected) document.getElementById(`row-${selected}`)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [selected]);

  const counts = {
    all: rows.length,
    review: rows.filter((r) => r.status === "pending" || r.status === "needs_review").length,
    accepted: rows.filter((r) => r.status === "accepted").length,
    rejected: rows.filter((r) => r.status === "rejected").length,
  };
  const shown = rows.filter((r) =>
    filter === "all" ? true : filter === "review" ? r.status === "pending" || r.status === "needs_review" : r.status === filter,
  );
  const art = shown.filter((r) => !r.element_id.startsWith("sheet."));
  const sheet = shown.filter((r) => r.element_id.startsWith("sheet."));
  const safeToBulk = rows.filter((r) => r.status === "pending" && r.verification !== "UNVERIFIED" && !r.warnings.length).length;

  if (!rows.length)
    return <div className="grid h-full place-items-center text-sm text-muted-foreground">The brief will build here as the agent works.</div>;

  const renderRow = (r: BriefRow) => {
    const rejected = r.status === "rejected";
    const isEdit = edit?.id === r.id;
    return (
      <tr
        key={r.id}
        id={`row-${r.id}`}
        onClick={() => onSelect(r.id)}
        className={cn(
          "fade-in cursor-pointer border-b align-top transition-colors hover:bg-muted/60",
          selected === r.id && "bg-primary/6 hover:bg-primary/8",
          r.status === "accepted" && "bg-emerald-500/4",
          rejected && "opacity-55",
        )}
      >
        <td className="py-2 pl-3 pr-1">
          <div className="flex flex-col items-start gap-1">
            <span className="font-mono text-[11px] font-semibold text-muted-foreground">{r.id}</span>
            <StatusPill s={r.status} />
          </div>
        </td>
        <td className={cn("px-2 py-2", rejected && "line-through")}>
          <div className="font-medium">{r.element}</div>
          <div className="mt-1 flex flex-wrap items-center gap-1">
            <OriginBadge origin={r.origin} />
            {r.edited && <Badge variant="gray">edited</Badge>}
          </div>
        </td>
        <td className={cn("px-2 py-2 text-muted-foreground", rejected && "line-through")}>
          <span className="whitespace-pre-wrap">{r.current_value}</span>
        </td>
        <td className="px-2 py-2" onClick={(e) => isEdit && e.stopPropagation()}>
          {isEdit ? (
            <div className="space-y-1">
              <textarea
                autoFocus
                value={edit.value}
                onChange={(e) => setEdit({ id: r.id, value: e.target.value })}
                onKeyDown={(e) => {
                  if (e.key === "Escape") setEdit(null);
                  if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
                    void onPatch(r.id, { new_value: edit.value, status: "accepted" });
                    setEdit(null);
                  }
                }}
                className="min-h-16 w-full rounded-md border bg-background p-1.5 text-xs outline-none focus:border-primary focus:ring-1 focus:ring-ring"
              />
              <div className="flex gap-1">
                <Button size="xs" onClick={() => { void onPatch(r.id, { new_value: edit.value, status: "accepted" }); setEdit(null); }}>
                  Save & accept
                </Button>
                <Button size="xs" variant="ghost" onClick={() => setEdit(null)}>Cancel</Button>
              </div>
            </div>
          ) : (
            <>
              <span className={cn("whitespace-pre-wrap font-medium", rejected && "line-through", /TBD|PLACEHOLDER|__/.test(r.new_value) && "text-amber-700 dark:text-amber-400")}>
                {r.new_value}
              </span>
              {r.warnings.map((w) => (
                <p key={w} className="mt-1 flex items-start gap-1 text-[11px] leading-snug text-amber-700 dark:text-amber-400">
                  <AlertTriangle className="mt-px size-3 shrink-0" />
                  {w}
                </p>
              ))}
            </>
          )}
        </td>
        <td className="px-2 py-2 text-[11px] text-muted-foreground">{r.location}</td>
        <td className="px-2 py-2 text-[11px]">{r.reason}</td>
        <td className="px-2 py-2 text-[11px] text-muted-foreground">
          <Tip content={r.source.length > 90 ? r.source : null}>
            <span className={cn(r.source.startsWith("User answer") && "font-medium text-foreground")}>
              {r.source.length > 90 ? r.source.slice(0, 90) + "…" : r.source}
            </span>
          </Tip>
        </td>
        <td className="px-2 py-2">
          <div className="flex flex-col items-start gap-1">
            <VerifyBadge v={r.verification} note={r.verification_note} />
            <ConfidenceDots c={r.confidence} />
          </div>
        </td>
        <td className="py-2 pl-1 pr-3" onClick={(e) => e.stopPropagation()}>
          <div className="flex gap-0.5">
            {rejected ? (
              <Tip content="Restore">
                <Button size="icon" variant="ghost" disabled={disabled} onClick={() => onPatch(r.id, { status: "pending" })} aria-label="Restore"><RotateCcw /></Button>
              </Tip>
            ) : (
              <>
                <Tip content={r.verification === "UNVERIFIED" ? "Accept anyway (value not verified!)" : "Accept"}>
                  <Button
                    size="icon"
                    variant={r.status === "accepted" ? "success" : "ghost"}
                    disabled={disabled}
                    onClick={() => onPatch(r.id, { status: r.status === "accepted" ? "pending" : "accepted" })}
                    aria-label="Accept"
                    className={r.status !== "accepted" ? "text-emerald-700 hover:bg-emerald-500/10" : ""}
                  >
                    <Check />
                  </Button>
                </Tip>
                <Tip content="Edit new value">
                  <Button size="icon" variant="ghost" disabled={disabled} onClick={() => setEdit({ id: r.id, value: r.new_value })} aria-label="Edit"><Pencil /></Button>
                </Tip>
                <Tip content="Reject (stays visible, excluded from export)">
                  <Button size="icon" variant="ghost" disabled={disabled} onClick={() => onPatch(r.id, { status: "rejected" })} aria-label="Reject" className="text-red-600 hover:bg-red-500/10"><X /></Button>
                </Tip>
              </>
            )}
          </div>
        </td>
      </tr>
    );
  };

  return (
    <div className="flex h-full flex-col">
      <div className="flex flex-wrap items-center gap-2 border-b px-3 py-2">
        {(["all", "review", "accepted", "rejected"] as Filter[]).map((f) => (
          <button
            key={f}
            onClick={() => setFilter(f)}
            className={cn("rounded-full px-2.5 py-0.5 text-xs transition-colors", filter === f ? "bg-foreground text-background" : "text-muted-foreground hover:bg-muted")}
          >
            {{ all: "All", review: "To review", accepted: "Accepted", rejected: "Rejected" }[f]} <span className="opacity-60">{counts[f]}</span>
          </button>
        ))}
        <div className="ml-auto flex items-center gap-2">
          <span className="hidden text-[11px] text-muted-foreground md:inline">AI-inferred, unverified and warned rows always need a human click.</span>
          <Tip content="Accepts pending rows that are verified and have no warnings. AI-inferred / flagged rows stay for you.">
            <Button size="sm" variant="outline" disabled={!safeToBulk || disabled} onClick={onAcceptAll}>
              <CheckCheck /> Accept {safeToBulk} safe row{safeToBulk === 1 ? "" : "s"}
            </Button>
          </Tip>
        </div>
      </div>
      <div className="min-h-0 flex-1 overflow-auto">
        <table className="w-full min-w-[1100px] border-collapse text-xs">
          <thead className="sticky top-0 z-10 bg-panel text-left text-[11px] uppercase tracking-wide text-muted-foreground shadow-[0_1px_0_var(--border)]">
            <tr>
              <th className="w-16 py-2 pl-3 pr-1 font-medium">#</th>
              <th className="w-40 px-2 font-medium">Element</th>
              <th className="w-44 px-2 font-medium">Current value on artwork</th>
              <th className="w-56 px-2 font-medium">New value</th>
              <th className="w-44 px-2 font-medium">Location on artwork</th>
              <th className="px-2 font-medium">Reason for change</th>
              <th className="w-48 px-2 font-medium">Source</th>
              <th className="w-28 px-2 font-medium">Checks</th>
              <th className="w-28 py-2 pl-1 pr-3 font-medium">Review</th>
            </tr>
          </thead>
          <tbody>
            {art.map(renderRow)}
            {sheet.length > 0 && (
              <tr>
                <td colSpan={9} className="bg-panel px-3 py-1.5 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                  Content sheet updates (not printed on the artwork)
                </td>
              </tr>
            )}
            {sheet.map(renderRow)}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function StatusPill({ s }: { s: RowStatus }) {
  const m = {
    pending: ["gray", "pending"],
    needs_review: ["amber", "review"],
    accepted: ["green", "accepted"],
    rejected: ["red", "rejected"],
  } as const;
  return <Badge variant={m[s][0]}>{m[s][1]}</Badge>;
}
