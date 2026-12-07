import { useEffect, useRef, useState } from "react";
import { HelpCircle } from "lucide-react";

import { GLOSSARY } from "@/lib/glossary";

export function GlossaryTerm({
  term,
  label,
}: {
  term: keyof typeof GLOSSARY | string;
  label?: string;
}) {
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLSpanElement | null>(null);
  const entry = GLOSSARY[term.toLowerCase()];

  useEffect(() => {
    if (!open) return;
    const onDocClick = (event: MouseEvent) => {
      if (
        containerRef.current &&
        !containerRef.current.contains(event.target as Node)
      ) {
        setOpen(false);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", onDocClick);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onDocClick);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  if (!entry) {
    return <span>{label ?? term}</span>;
  }

  return (
    <span ref={containerRef} className="relative inline-flex items-center gap-1">
      <span>{label ?? term}</span>
      <button
        type="button"
        onClick={(e) => {
          e.stopPropagation();
          setOpen((prev) => !prev);
        }}
        aria-label={`Explain ${entry.term}`}
        aria-expanded={open}
        className="inline-flex h-4 w-4 items-center justify-center rounded-full text-muted-foreground hover:bg-surface-elevated hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
      >
        <HelpCircle className="h-3.5 w-3.5" />
      </button>
      {open && (
        <span
          role="dialog"
          aria-label={entry.title}
          className="absolute left-0 top-full z-50 mt-1.5 w-72 rounded-lg border border-border bg-surface p-3 text-left text-xs shadow-xl"
        >
          <span className="block font-semibold text-foreground">
            {entry.title}
          </span>
          <span className="mt-1 block leading-relaxed text-muted-foreground font-normal">
            {entry.definition}
          </span>
        </span>
      )}
    </span>
  );
}
