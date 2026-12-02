import { AlertTriangle, Bot, CheckCircle2, FileSpreadsheet, Mail, ShieldCheck, User } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Tip } from "@/components/ui/tooltip";
import type { Confidence, Origin, Verification } from "@/types";

const ORIGIN = {
  email: { label: "Email", icon: Mail, variant: "blue", tip: "Explicitly requested in the email" },
  agent: { label: "AI inferred", icon: Bot, variant: "amber", tip: "The agent's own inference: review before accepting" },
  rule: { label: "Rule", icon: ShieldCheck, variant: "violet", tip: "Added by a deterministic rule (safety net), not the AI" },
  user: { label: "You", icon: User, variant: "gray", tip: "Added or changed by you" },
} as const;

export function OriginBadge({ origin, compact }: { origin: Origin; compact?: boolean }) {
  const o = ORIGIN[origin];
  return (
    <Tip content={o.tip}>
      <Badge variant={o.variant}>
        <o.icon />
        {!compact && o.label}
        {compact && <span className="sr-only">{o.label}</span>}
      </Badge>
    </Tip>
  );
}

export function ConfidenceDots({ c }: { c: Confidence }) {
  const n = c === "high" ? 3 : c === "med" ? 2 : 1;
  return (
    <Tip content={`Confidence: ${c}`}>
      <span className="inline-flex items-center gap-0.5" aria-label={`confidence ${c}`}>
        {[0, 1, 2].map((i) => (
          <span key={i} className={i < n ? (n === 1 ? "size-1.5 rounded-full bg-red-500" : n === 2 ? "size-1.5 rounded-full bg-amber-500" : "size-1.5 rounded-full bg-emerald-500") : "size-1.5 rounded-full bg-border"} />
        ))}
      </span>
    </Tip>
  );
}

export function VerifyBadge({ v, note }: { v: Verification; note: string | null }) {
  if (v === "VERIFIED")
    return (
      <Tip content={note}>
        <Badge variant="green"><CheckCircle2 />verified</Badge>
      </Tip>
    );
  if (v === "VERIFIED_SHEET")
    return (
      <Tip content={note}>
        <Badge variant="green"><FileSpreadsheet />matches sheet</Badge>
      </Tip>
    );
  if (v === "UNVERIFIED")
    return (
      <Tip content={note}>
        <Badge variant="red"><AlertTriangle />UNVERIFIED</Badge>
      </Tip>
    );
  return (
    <Tip content={note}>
      <Badge variant="outline">new</Badge>
    </Tip>
  );
}
