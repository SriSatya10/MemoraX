import type { ContextMap } from "@/api/types";

export function formatUtcTimestamp(value?: string | null): string {
  if (!value) {
    return "Open (Unbounded)";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value;
  }
  return date.toISOString().replace("T", " ").replace(".000Z", "Z");
}

export function formatShortId(id?: string | null): string {
  if (!id) {
    return "—";
  }
  return id.length > 12 ? `${id.slice(0, 8)}…${id.slice(-4)}` : id;
}

export function formatConfidence(value?: number | null): string {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return "—";
  }
  return `${(value * 100).toFixed(1)}% (${value.toFixed(3)})`;
}

export function formatContextEntries(context: ContextMap | undefined | null): string[] {
  if (!context) {
    return [];
  }
  return Object.entries(context).map(
    ([key, values]) => `${key}: ${values.join(", ")}`,
  );
}

