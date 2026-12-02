import { cva, type VariantProps } from "class-variance-authority";
import * as React from "react";

import { cn } from "@/lib/utils";

const badgeVariants = cva(
  "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-medium leading-4 whitespace-nowrap [&_svg]:size-3",
  {
    variants: {
      variant: {
        default: "border-transparent bg-primary/10 text-primary",
        outline: "border-border text-muted-foreground",
        red: "border-transparent bg-red-500/12 text-red-700 dark:text-red-300",
        amber: "border-transparent bg-amber-500/15 text-amber-800 dark:text-amber-300",
        green: "border-transparent bg-emerald-500/12 text-emerald-700 dark:text-emerald-300",
        blue: "border-transparent bg-sky-500/12 text-sky-700 dark:text-sky-300",
        violet: "border-transparent bg-violet-500/12 text-violet-700 dark:text-violet-300",
        gray: "border-transparent bg-muted text-muted-foreground",
      },
    },
    defaultVariants: { variant: "default" },
  },
);

export interface BadgeProps extends React.HTMLAttributes<HTMLSpanElement>, VariantProps<typeof badgeVariants> {}

export function Badge({ className, variant, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ variant }), className)} {...props} />;
}
