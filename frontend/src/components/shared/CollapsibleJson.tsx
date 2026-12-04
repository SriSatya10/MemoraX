import { useState } from "react";
import { ChevronDown, ChevronRight, Code2 } from "lucide-react";

import { Button } from "@/components/ui/button";

interface CollapsibleJsonProps {
  label?: string;
  data: unknown;
}

export function CollapsibleJson({
  label = "Technical JSON Payload",
  data,
}: CollapsibleJsonProps) {
  const [open, setOpen] = useState(false);

  return (
    <div className="rounded-md border border-border bg-background/60">
      <Button
        type="button"
        variant="ghost"
        size="sm"
        className="w-full justify-between px-3 py-2 text-xs text-muted-foreground hover:text-foreground"
        onClick={() => setOpen((prev) => !prev)}
        aria-expanded={open}
      >
        <span className="flex items-center gap-2 font-mono">
          <Code2 className="h-3.5 w-3.5" />
          {label}
        </span>
        {open ? (
          <ChevronDown className="h-4 w-4" />
        ) : (
          <ChevronRight className="h-4 w-4" />
        )}
      </Button>
      {open && (
        <pre className="max-h-80 overflow-auto border-t border-border p-3 font-mono text-xs text-slate-300">
          {JSON.stringify(data, null, 2)}
        </pre>
      )}
    </div>
  );
}

