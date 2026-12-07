import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";

import { cn } from "@/lib/utils";

const badgeVariants = cva(
  "inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 text-xs font-medium tracking-tight transition-colors",
  {
    variants: {
      variant: {
        default:
          "border-primary/30 bg-primary/15 text-primary",
        secondary:
          "border-border bg-secondary text-secondary-foreground",
        outline:
          "border-border bg-transparent text-muted-foreground",
        active:
          "border-emerald-500/30 bg-emerald-500/15 text-emerald-400",
        superseded:
          "border-slate-500/30 bg-slate-500/15 text-slate-300",
        quarantined:
          "border-amber-500/30 bg-amber-500/15 text-amber-400",
        reverted:
          "border-rose-500/30 bg-rose-500/15 text-rose-400",
        recheck:
          "border-orange-500/30 bg-orange-500/15 text-orange-400",
        modified:
          "border-purple-500/30 bg-purple-500/15 text-purple-300",
        coexist:
          "border-sky-500/30 bg-sky-500/15 text-sky-300",
      },
    },
    defaultVariants: {
      variant: "default",
    },
  },
);

export interface BadgeProps
  extends React.HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {}

function Badge({ className, variant, ...props }: BadgeProps) {
  return (
    <span className={cn(badgeVariants({ variant }), className)} {...props} />
  );
}

export { Badge, badgeVariants };

