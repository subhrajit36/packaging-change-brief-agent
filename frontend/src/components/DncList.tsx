import { ShieldCheck, Trash2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Tip } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";
import type { DoNotChange } from "@/types";

import { OriginBadge } from "./badges";

interface Props {
  items: DoNotChange[];
  selected: string | null;
  onSelect: (elementId: string) => void;
  onRemove: (elementId: string) => Promise<void>;
  disabled: boolean;
}

export function DncList({ items, selected, onSelect, onRemove, disabled }: Props) {
  if (!items.length)
    return <div className="grid h-full place-items-center text-sm text-muted-foreground">Elements the designer must leave untouched will be listed here.</div>;
  return (
    <div className="h-full overflow-auto">
      <p className="border-b px-3 py-2 text-[11px] text-muted-foreground">
        Shown in green on the artwork. These go into the brief as an explicit "do not touch" list, so the agency doesn't tidy up things nobody asked for.
      </p>
      <ul className="divide-y">
        {items.map((d) => (
          <li
            key={d.element_id}
            id={`row-dnc:${d.element_id}`}
            onClick={() => onSelect(d.element_id)}
            className={cn("flex cursor-pointer items-start gap-3 px-3 py-2 text-xs hover:bg-muted/60", selected === `dnc:${d.element_id}` && "bg-emerald-500/8")}
          >
            <ShieldCheck className="mt-0.5 size-4 shrink-0 text-emerald-600" />
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2">
                <span className="font-medium">{d.element}</span>
                <span className="font-mono text-[10px] text-muted-foreground">{d.element_id}</span>
              </div>
              <p className="text-muted-foreground">{d.reason}</p>
            </div>
            <OriginBadge origin={d.origin} compact />
            <Tip content="Remove from the do-not-change list">
              <Button
                size="icon"
                variant="ghost"
                disabled={disabled}
                onClick={(e) => {
                  e.stopPropagation();
                  void onRemove(d.element_id);
                }}
                aria-label="Remove"
              >
                <Trash2 />
              </Button>
            </Tip>
          </li>
        ))}
      </ul>
    </div>
  );
}
