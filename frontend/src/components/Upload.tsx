import { ArrowRight, FileSpreadsheet, FileText, Loader2, Mail, Sparkles, Upload as UploadIcon, X } from "lucide-react";
import { useRef, useState } from "react";

import { api } from "@/api";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

interface Props {
  onCreated: (id: string) => void;
}

export function Upload({ onCreated }: Props) {
  const [artwork, setArtwork] = useState<File | "sample" | null>(null);
  const [spec, setSpec] = useState<File | "sample" | null>(null);
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const useSample = async () => {
    setErr(null);
    try {
      const s = await api.sample();
      setArtwork("sample");
      setSpec("sample");
      setEmail(s.email.trim());
    } catch (e) {
      setErr(String(e));
    }
  };

  const ready = artwork && spec && email.trim().length > 10;

  const start = async () => {
    setBusy(true);
    setErr(null);
    const f = new FormData();
    if (artwork instanceof File) f.append("artwork", artwork);
    if (spec instanceof File) f.append("spec", spec);
    f.append("email", email);
    try {
      const { id } = await api.createSession(f);
      onCreated(id);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  };

  return (
    <div className="min-h-full bg-panel">
      <div className="mx-auto max-w-5xl px-4 py-10 sm:py-14">
        <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
          <div>
            <div className="mb-2 flex items-center gap-2 text-sm font-semibold text-primary">
              <Logo /> ArtBrief
            </div>
            <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">Turn a change-request email into a designer brief</h1>
            <p className="mt-2 max-w-2xl text-sm text-muted-foreground">
              Drop in the current artwork, the approved content sheet and the email. An AI agent finds every requested and implied
              change, locates it on the pack, flags conflicts and asks what it can't know. You approve each line before export.
            </p>
          </div>
          <Button variant="outline" onClick={useSample}>
            <Sparkles /> Use sample (Berry Crunch)
          </Button>
        </div>

        <div className="grid gap-4 md:grid-cols-2">
          <Drop
            icon={FileText}
            title="Artwork PDF"
            hint="Dieline artwork with live text"
            accept=".pdf"
            value={artwork}
            sampleName="artwork.pdf · 1292×1081 pt"
            onFile={setArtwork}
          />
          <Drop
            icon={FileSpreadsheet}
            title="Content sheet"
            hint="Approved spec sheet (.xlsx)"
            accept=".xlsx"
            value={spec}
            sampleName="content_sheet.xlsx · Content Sheet - US"
            onFile={setSpec}
          />
          <div className="rounded-xl border bg-background p-4 md:col-span-2">
            <div className="mb-2 flex items-center gap-2 text-sm font-medium">
              <Mail className="size-4 text-muted-foreground" /> Change-request email
            </div>
            <textarea
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              onDragOver={(e) => e.preventDefault()}
              onDrop={async (e) => {
                e.preventDefault();
                const f = e.dataTransfer.files[0];
                if (f) setEmail(await f.text());
              }}
              placeholder="Paste the email here, or drop a .txt / .eml file"
              className="h-32 w-full resize-y rounded-md border bg-panel p-3 text-sm outline-none focus:border-primary focus:ring-1 focus:ring-ring"
            />
          </div>
        </div>

        {err && <p className="mt-4 rounded-md border border-red-500/30 bg-red-500/5 p-3 text-sm text-red-700 dark:text-red-300">{err}</p>}

        <div className="mt-6 flex flex-wrap items-center justify-between gap-4">
          <p className="max-w-xl text-xs text-muted-foreground">
            Every value the AI claims is checked against the parsed artwork. Unverified claims are flagged, missing numbers become
            TBD plus a question, and a deterministic rule set catches implied changes the AI misses.
          </p>
          <Button size="lg" disabled={!ready || busy} onClick={start}>
            {busy ? <Loader2 className="animate-spin" /> : <ArrowRight />}
            {busy ? "Parsing artwork…" : "Analyse"}
          </Button>
        </div>

        <HowItWorks />
      </div>
    </div>
  );
}

function Drop({
  icon: Icon, title, hint, accept, value, sampleName, onFile,
}: {
  icon: typeof FileText;
  title: string;
  hint: string;
  accept: string;
  value: File | "sample" | null;
  sampleName: string;
  onFile: (f: File | "sample" | null) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const name = value === "sample" ? `Sample: ${sampleName}` : value?.name;
  return (
    <div
      onClick={() => input.current?.click()}
      onDragOver={(e) => {
        e.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setOver(false);
        const f = e.dataTransfer.files[0];
        if (f) onFile(f);
      }}
      className={cn(
        "flex cursor-pointer items-center gap-4 rounded-xl border-2 border-dashed bg-background p-5 transition-colors hover:border-primary/60",
        over && "border-primary bg-primary/5",
        value && "border-solid border-emerald-500/50",
      )}
    >
      <div className={cn("grid size-11 place-items-center rounded-lg", value ? "bg-emerald-500/10 text-emerald-600" : "bg-muted text-muted-foreground")}>
        <Icon className="size-5" />
      </div>
      <div className="min-w-0 flex-1">
        <div className="text-sm font-medium">{title}</div>
        <div className="truncate text-xs text-muted-foreground">{name ?? hint}</div>
      </div>
      {value ? (
        <button
          className="rounded p-1 text-muted-foreground hover:bg-muted"
          onClick={(e) => {
            e.stopPropagation();
            onFile(null);
          }}
          aria-label="Clear"
        >
          <X className="size-4" />
        </button>
      ) : (
        <UploadIcon className="size-4 text-muted-foreground" />
      )}
      <input ref={input} type="file" accept={accept} hidden onChange={(e) => e.target.files?.[0] && onFile(e.target.files[0])} />
    </div>
  );
}

function HowItWorks() {
  const steps = [
    ["Parse", "The PDF text layer is read deterministically: panels from the dieline, curved text joined, guide text and hidden layers detected."],
    ["Agent", "Amazon Ergo reads the email and works through tools: it looks up elements, compares with the sheet and proposes each change."],
    ["Verify", "Code checks every claim: the current value must exist verbatim, no invented numbers, and email quotes must be real."],
    ["Safety net", "A rule map adds implied changes the agent missed (servings, added sugars, net quantity…) and says so."],
    ["You decide", "Answer questions, resolve conflicts, then accept, edit or reject each row. Only accepted rows are exported."],
  ];
  return (
    <div className="mt-12 grid gap-3 sm:grid-cols-5">
      {steps.map(([t, d], i) => (
        <div key={t} className="rounded-lg border bg-background p-3">
          <div className="text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">Step {i + 1}</div>
          <div className="text-sm font-semibold">{t}</div>
          <p className="mt-1 text-xs leading-relaxed text-muted-foreground">{d}</p>
        </div>
      ))}
    </div>
  );
}

export function Logo() {
  return (
    <svg viewBox="0 0 24 24" className="size-5" aria-hidden>
      <rect x="3" y="3" width="18" height="18" rx="4" fill="currentColor" opacity="0.15" />
      <path d="M7 8h10M7 12h6M7 16h8" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
      <circle cx="17.5" cy="15.5" r="2.5" fill="currentColor" />
    </svg>
  );
}
