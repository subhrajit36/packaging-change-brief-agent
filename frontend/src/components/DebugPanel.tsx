import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import type { SessionState } from "@/types";

export function DebugPanel({ s }: { s: SessionState }) {
  const [open, setOpen] = useState<number | null>(null);
  const calls = s.llm_calls;
  const tin = calls.reduce((a, c) => a + c.input_tokens, 0);
  const tout = calls.reduce((a, c) => a + c.output_tokens, 0);
  const cost = calls.reduce((a, c) => a + c.cost_usd, 0);
  const ms = calls.reduce((a, c) => a + c.latency_ms, 0);
  const maxMs = Math.max(1, ...calls.map((c) => c.latency_ms));
  const retries = calls.reduce((a, c) => a + c.retries, 0);
  const failed = s.tool_calls.filter((t) => !t.ok).length;

  return (
    <div className="h-full overflow-auto p-3 text-xs">
      <div className="mb-3 grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-7">
        <Kpi label="Model" value={calls[0]?.model ?? s.provider} small />
        <Kpi label="Model calls" value={calls.length} />
        <Kpi label="Tool calls" value={s.tool_calls.length} sub={failed ? `${failed} errored` : undefined} />
        <Kpi label="Input tokens" value={tin.toLocaleString()} />
        <Kpi label="Output tokens" value={tout.toLocaleString()} />
        <Kpi label="Est. cost" value={`$${cost.toFixed(4)}`} sub="$1/M in · $3/M out" />
        <Kpi label="Model time" value={`${(ms / 1000).toFixed(1)} s`} sub={retries ? `${retries} throttle retries` : undefined} />
      </div>
      {s.provider === "replay" && (
        <p className="mb-3 rounded-md border border-amber-500/30 bg-amber-500/5 p-2 text-amber-800 dark:text-amber-300">
          Offline replay: model turns come from a recorded transcript; tool results, validation and rules ran live.
        </p>
      )}

      <h3 className="mb-1.5 font-semibold">Model calls</h3>
      <table className="mb-4 w-full border-collapse">
        <thead className="text-left text-[10px] uppercase tracking-wide text-muted-foreground">
          <tr className="border-b">
            <th className="py-1 pr-2">#</th>
            <th className="pr-2">Latency</th>
            <th className="pr-2 text-right">In</th>
            <th className="pr-2 text-right">Out</th>
            <th className="pr-2 text-right">Cost</th>
            <th className="pr-2">Stop</th>
            <th>Tools requested</th>
          </tr>
        </thead>
        <tbody className="font-mono text-[11px]">
          {calls.map((c) => (
            <tr key={c.n} className="border-b">
              <td className="py-1 pr-2 text-muted-foreground">{c.n}</td>
              <td className="w-48 pr-2">
                <div className="flex items-center gap-2">
                  <div className="h-2 flex-1 rounded-full bg-muted">
                    <div className="h-2 rounded-full bg-primary/70" style={{ width: `${(c.latency_ms / maxMs) * 100}%` }} />
                  </div>
                  <span className="w-14 text-right">{(c.latency_ms / 1000).toFixed(2)}s</span>
                </div>
              </td>
              <td className="pr-2 text-right">{c.input_tokens.toLocaleString()}</td>
              <td className="pr-2 text-right">{c.output_tokens.toLocaleString()}</td>
              <td className="pr-2 text-right">${c.cost_usd.toFixed(4)}</td>
              <td className="pr-2">{c.stop_reason}{c.retries ? <Badge variant="amber" className="ml-1">{c.retries} retry</Badge> : null}</td>
              <td className="font-sans">
                <div className="flex flex-wrap gap-1">
                  {c.tool_calls.map((t, i) => (
                    <span key={i} className="rounded bg-muted px-1 py-px font-mono text-[10px]">{t}</span>
                  ))}
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      <h3 className="mb-1.5 font-semibold">Tool calls <span className="font-normal text-muted-foreground">(click to expand)</span></h3>
      <div className="divide-y rounded-md border">
        {s.tool_calls.map((t) => (
          <div key={t.n} className={cn("cursor-pointer px-2 py-1 hover:bg-muted/60", !t.ok && "bg-red-500/5")} onClick={() => setOpen(open === t.n ? null : t.n)}>
            <div className="flex items-center gap-2 font-mono text-[11px]">
              <span className="w-6 text-muted-foreground">{t.n}</span>
              <span className={cn("font-semibold", !t.ok && "text-red-600")}>{t.name}</span>
              <span className="truncate text-muted-foreground">{JSON.stringify(t.input)}</span>
              <span className="ml-auto shrink-0 text-muted-foreground">{t.ms} ms</span>
            </div>
            {open === t.n && (
              <div className="mt-1 grid gap-1 pl-8 font-mono text-[10.5px]">
                <pre className="whitespace-pre-wrap rounded bg-muted p-1.5">{JSON.stringify(t.input, null, 1)}</pre>
                <pre className="whitespace-pre-wrap rounded bg-muted p-1.5">{t.output_summary}</pre>
              </div>
            )}
          </div>
        ))}
        {!s.tool_calls.length && <p className="p-3 text-center text-muted-foreground">No tool calls yet.</p>}
      </div>
    </div>
  );
}

function Kpi({ label, value, sub, small }: { label: string; value: string | number; sub?: string; small?: boolean }) {
  return (
    <div className="rounded-lg border bg-background p-2">
      <div className="text-[10px] uppercase tracking-wide text-muted-foreground">{label}</div>
      <div className={cn("mt-0.5 font-semibold tabular-nums", small ? "truncate text-xs" : "text-lg leading-6")} title={String(value)}>{value}</div>
      {sub && <div className="text-[10px] text-muted-foreground">{sub}</div>}
    </div>
  );
}
