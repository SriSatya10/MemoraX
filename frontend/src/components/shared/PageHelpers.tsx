import { ChevronDown } from "lucide-react";
import { Link } from "react-router-dom";

import { Button } from "@/components/ui/button";

export function SkeletonRows({ rows = 4 }: { rows?: number }) {
  return (
    <div className="space-y-3 py-2" aria-busy="true" aria-label="Loading content">
      {Array.from({ length: rows }).map((_, idx) => (
        <div
          key={idx}
          className="h-12 animate-pulse rounded-lg border border-border bg-background/60"
        />
      ))}
    </div>
  );
}

export function FriendlyEmptyState({
  title,
  description,
  actionLabel = "Run the demo",
  actionTo = "/demo",
}: {
  title: string;
  description: string;
  actionLabel?: string;
  actionTo?: string;
}) {
  return (
    <div className="rounded-xl border border-border bg-background/60 p-6 text-center space-y-3">
      <p className="text-base font-medium text-foreground">{title}</p>
      <p className="mx-auto max-w-md text-sm text-muted-foreground">
        {description}
      </p>
      <div className="pt-1">
        <Button asChild size="sm">
          <Link to={actionTo}>{actionLabel}</Link>
        </Button>
      </div>
    </div>
  );
}

export function MoreOptionsToggle({
  open,
  onToggle,
  label = "More options",
}: {
  open: boolean;
  onToggle: () => void;
  label?: string;
}) {
  return (
    <Button
      type="button"
      variant="ghost"
      size="sm"
      onClick={onToggle}
      aria-expanded={open}
    >
      <ChevronDown
        className={`h-4 w-4 transition-transform ${open ? "rotate-180" : ""}`}
      />
      {label}
    </Button>
  );
}
