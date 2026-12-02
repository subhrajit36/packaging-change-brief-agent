import { CheckCircle2, CircleHelp, Lightbulb, Pencil, Send, Swords } from "lucide-react";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import type { Conflict, Question } from "@/types";

import { OriginBadge } from "./badges";

interface Props {
  questions: Question[];
  conflicts: Conflict[];
  running: boolean;
  focused: string | null;
  onEvidence: (elementId: string) => void;
  onSubmit: (answers: Record<string, string>) => Promise<void>;
}

export function QuestionsPanel({ questions, conflicts, running, focused, onEvidence, onSubmit }: Props) {
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [editing, setEditing] = useState<Record<string, boolean>>({});
  const [busy, setBusy] = useState(false);

  const pending = Object.entries(drafts).filter(([, v]) => v.trim());
  const sevOrder = { blocking: 0, warning: 1, info: 2 } as const;
  const cs = [...conflicts].sort((a, b) => Number(!!a.resolution) - Number(!!b.resolution) || sevOrder[a.severity] - sevOrder[b.severity]);
  const qs = [...questions].sort((a, b) => Number(!!a.answer) - Number(!!b.answer) || Number(b.blocking) - Number(a.blocking));
  const openBlocking =
    questions.filter((q) => q.blocking && !q.answer).length + conflicts.filter((c) => c.severity === "blocking" && !c.resolution).length;

  const submit = async () => {
    setBusy(true);
    try {
      await onSubmit(Object.fromEntries(pending));
      setDrafts({});
      setEditing({});
    } finally {
      setBusy(false);
    }
  };

  const card = (id: string, kind: "q" | "c", body: React.ReactNode, done: boolean) => (
    <div
      key={id}
      id={`qc-${id}`}
      className={cn(
        "fade-in rounded-lg border bg-background p-3 shadow-xs transition-shadow",
        done && !editing[id] && "bg-panel opacity-80",
        focused === id && "ring-2 ring-ring",
        kind === "c" && !done && "border-l-4 border-l-amber-500",
      )}
    >
      {body}
    </div>
  );

  const answerArea = (id: string, suggestions: string[], current: string | null) => {
    if (current && !editing[id])
      return (
        <div className="mt-2 flex items-start justify-between gap-2 rounded-md bg-emerald-500/8 px-2 py-1.5 text-xs">
          <span className="flex items-start gap-1.5 text-emerald-800 dark:text-emerald-300">
            <CheckCircle2 className="mt-0.5 size-3.5 shrink-0" />
            <span>{current}</span>
          </span>
          <button className="shrink-0 text-muted-foreground hover:text-foreground" onClick={() => setEditing((e) => ({ ...e, [id]: true }))} aria-label="Change answer">
            <Pencil className="size-3.5" />
          </button>
        </div>
      );
    return (
      <div className="mt-2 space-y-1.5">
        {suggestions.length > 0 && (
          <div className="flex flex-wrap gap-1">
            {suggestions.map((s, i) => (
              <button
                key={s}
                onClick={() => setDrafts((d) => ({ ...d, [id]: s }))}
                className={cn(
                  "rounded-full border px-2 py-0.5 text-left text-[11px] transition-colors hover:border-primary hover:text-primary",
                  drafts[id] === s && "border-primary bg-primary/10 text-primary",
                  i === 0 && !drafts[id] && "border-dashed",
                )}
              >
                {s}
              </button>
            ))}
          </div>
        )}
        <input
          value={drafts[id] ?? ""}
          onChange={(e) => setDrafts((d) => ({ ...d, [id]: e.target.value }))}
          placeholder={suggestions.length ? "…or type your own answer" : "Type your answer"}
          className="h-7 w-full rounded-md border bg-background px-2 text-xs outline-none focus:border-primary focus:ring-1 focus:ring-ring"
        />
      </div>
    );
  };

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center justify-between border-b px-3 py-2">
        <h2 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Questions & conflicts</h2>
        {openBlocking > 0 ? (
          <Badge variant="red">{openBlocking} blocking open</Badge>
        ) : questions.length + conflicts.length ? (
          <Badge variant="green">no blockers</Badge>
        ) : null}
      </div>
      <div className="min-h-0 flex-1 space-y-2 overflow-y-auto p-2.5">
        {!questions.length && !conflicts.length && (
          <p className="py-6 text-center text-xs text-muted-foreground">Conflicts and questions the agent needs you to decide will appear here.</p>
        )}
        {cs.map((c) =>
          card(
            c.id,
            "c",
            <>
              <div className="mb-1 flex items-center gap-1.5">
                <Swords className="size-3.5 text-amber-600" />
                <span className="text-xs font-semibold">{c.id}</span>
                <Badge variant={c.severity === "blocking" ? "red" : c.severity === "warning" ? "amber" : "blue"}>
                  {c.severity === "info" ? "FYI" : c.severity}
                </Badge>
                <OriginBadge origin={c.origin} compact />
              </div>
              <p className="text-xs leading-relaxed">{c.description}</p>
              {c.evidence.length > 0 && (
                <div className="mt-1.5 flex flex-wrap gap-1">
                  {c.evidence.map((ev) => (
                    <button key={ev} onClick={() => onEvidence(ev)} className="rounded bg-muted px-1.5 py-px font-mono text-[10px] text-muted-foreground hover:bg-primary/10 hover:text-primary">
                      {ev}
                    </button>
                  ))}
                </div>
              )}
              {c.recommendation && !c.resolution && (
                <p className="mt-1.5 flex items-start gap-1 text-[11px] text-muted-foreground">
                  <Lightbulb className="mt-px size-3 shrink-0 text-amber-500" /> Recommended: {c.recommendation}
                </p>
              )}
              {answerArea(c.id, c.options, c.resolution)}
            </>,
            !!c.resolution,
          ),
        )}
        {qs.map((q) =>
          card(
            q.id,
            "q",
            <>
              <div className="mb-1 flex items-center gap-1.5">
                <CircleHelp className="size-3.5 text-sky-600" />
                <span className="text-xs font-semibold">{q.id}</span>
                {q.blocking && <Badge variant="red">blocking</Badge>}
                <OriginBadge origin={q.origin} compact />
              </div>
              <p className="text-xs font-medium leading-relaxed">{q.question}</p>
              <p className="mt-0.5 text-[11px] leading-relaxed text-muted-foreground">{q.why_needed}</p>
              {answerArea(q.id, q.suggested_answers, q.answer)}
            </>,
            !!q.answer,
          ),
        )}
      </div>
      <div className="border-t p-2.5">
        <Button className="w-full" disabled={!pending.length || running || busy} onClick={submit}>
          <Send />
          {pending.length ? `Submit ${pending.length} answer${pending.length > 1 ? "s" : ""} & update brief` : "Answer above to update the brief"}
        </Button>
      </div>
    </div>
  );
}
