import { useEffect, useState } from "react";
import { ArrowRight, PlayCircle, PlusCircle, ShieldAlert } from "lucide-react";
import { Link } from "react-router-dom";

import { checkHealth, listMemories, listQuarantine } from "@/api/endpoints";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";

interface LiveSummary {
  loading: boolean;
  offline: boolean;
  factsSaved: number;
  needsReview: number;
}

const OUTCOME_CARDS = [
  {
    title: "Replace",
    badge: "UPDATE",
    colorClass: "border-emerald-500/35 bg-emerald-500/10 text-emerald-300",
    borderAccent: "border-emerald-500/25",
    example:
      "Server A moved to Python 3.12. The old 3.10 is kept as history.",
  },
  {
    title: "Modify",
    badge: "MODIFY",
    colorClass: "border-purple-500/35 bg-purple-500/10 text-purple-300",
    borderAccent: "border-purple-500/25",
    example:
      "Server A now runs 3.12.4. The value was refined, not replaced.",
  },
  {
    title: "Keep both",
    badge: "COEXIST",
    colorClass: "border-sky-500/35 bg-sky-500/10 text-sky-300",
    borderAccent: "border-sky-500/25",
    example: "Staging uses 3.11 while Production uses 3.12.",
  },
  {
    title: "Reject",
    badge: "REJECT",
    colorClass: "border-rose-500/35 bg-rose-500/10 text-rose-300",
    borderAccent: "border-rose-500/25",
    example:
      "A random chat message disagrees with the audit log. It goes to review.",
  },
] as const;

export function HomePage() {
  const [summary, setSummary] = useState<LiveSummary>({
    loading: true,
    offline: false,
    factsSaved: 0,
    needsReview: 0,
  });

  useEffect(() => {
    let active = true;
    async function load() {
      try {
        const [health, activeMems, quarantine] = await Promise.all([
          checkHealth(),
          listMemories({ status: "ACTIVE", open_tx_only: true }),
          listQuarantine(),
        ]);
        if (!active) return;
        const flaggedActive = activeMems.filter((m) => m.needs_review).length;
        setSummary({
          loading: false,
          offline: false,
          factsSaved: activeMems.length || health.memories_count,
          needsReview: quarantine.length + flaggedActive,
        });
      } catch {
        if (!active) return;
        setSummary({
          loading: false,
          offline: true,
          factsSaved: 0,
          needsReview: 0,
        });
      }
    }
    void load();
    return () => {
      active = false;
    };
  }, []);

  return (
    <div className="mx-auto max-w-[1100px] space-y-10 py-4">
      {/* Hero Section */}
      <section className="rounded-xl border border-border bg-surface/80 px-6 py-10 text-center sm:px-10 sm:py-12">
        <p className="mx-auto mb-3 inline-flex items-center rounded-full border border-primary/30 bg-primary/10 px-3 py-1 text-xs font-medium text-primary">
          Conflict-Aware AI Memory
        </p>
        <h1 className="text-4xl font-bold tracking-tight text-foreground sm:text-5xl">
          MemoraX
        </h1>
        <p className="mt-3 text-xl font-medium text-foreground/90 sm:text-2xl">
          AI memory that knows what&apos;s still true.
        </p>
        <p className="mx-auto mt-4 max-w-2xl text-base leading-relaxed text-muted-foreground">
          When new information conflicts with old, MemoraX decides whether to
          replace it, modify it, keep both, or reject it, and remembers why.
        </p>

        <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
          <Button asChild size="lg" className="h-11 px-6 text-base">
            <Link to="/demo">
              <PlayCircle className="h-5 w-5" />
              Watch the 60-second demo
            </Link>
          </Button>
          <Button
            asChild
            variant="outline"
            size="lg"
            className="h-11 px-6 text-base"
          >
            <Link to="/add">
              <PlusCircle className="h-5 w-5" />
              Try it yourself
            </Link>
          </Button>
        </div>
      </section>

      {/* 4 Outcomes Row */}
      <section aria-label="How MemoraX resolves conflicting facts" className="space-y-4">
        <div className="flex items-baseline justify-between gap-4">
          <h2 className="text-lg font-semibold tracking-tight text-foreground">
            Four clear outcomes for every new claim
          </h2>
          <Link
            to="/ask"
            className="inline-flex items-center gap-1 text-sm font-medium text-primary hover:underline"
          >
            Ask Memory
            <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        </div>

        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {OUTCOME_CARDS.map((card) => (
            <Card
              key={card.title}
              className={`rounded-xl border bg-surface/90 ${card.borderAccent}`}
            >
              <CardHeader className="pb-2">
                <div className="flex items-center justify-between gap-2">
                  <CardTitle className="text-base">{card.title}</CardTitle>
                  <span
                    className={`rounded-md border px-2 py-0.5 text-[11px] font-semibold ${card.colorClass}`}
                  >
                    {card.title}
                  </span>
                </div>
              </CardHeader>
              <CardContent>
                <p className="text-sm leading-relaxed text-muted-foreground">
                  {card.example}
                </p>
              </CardContent>
            </Card>
          ))}
        </div>
      </section>

      {/* Compact Live-Status Strip */}
      <section aria-label="Live memory status">
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-surface px-5 py-3.5 text-sm">
          {summary.loading ? (
            <div className="flex w-full items-center justify-between gap-3 animate-pulse">
              <span className="h-4 w-48 rounded bg-surface-elevated" />
              <span className="h-4 w-28 rounded bg-surface-elevated" />
            </div>
          ) : summary.offline ? (
            <>
              <div className="flex items-center gap-2 text-amber-300">
                <ShieldAlert className="h-4 w-4 shrink-0" />
                <span>
                  Backend API is not connected yet. Start the backend with demo
                  mode enabled to run the walkthrough.
                </span>
              </div>
              <Link
                to="/demo"
                className="text-sm font-medium text-primary hover:underline"
              >
                Open Demo
              </Link>
            </>
          ) : (
            <>
              <div className="flex flex-wrap items-center gap-2 text-foreground">
                <span className="h-2.5 w-2.5 rounded-full bg-emerald-400" />
                <span className="font-medium">
                  {summary.factsSaved}{" "}
                  {summary.factsSaved === 1 ? "fact saved" : "facts saved"}
                </span>
                <span className="text-muted-foreground">•</span>
                <span
                  className={
                    summary.needsReview > 0
                      ? "font-medium text-amber-300"
                      : "text-muted-foreground"
                  }
                >
                  {summary.needsReview} needs review
                </span>
              </div>
              <div className="flex items-center gap-4 text-xs">
                <Link
                  to="/advanced/review"
                  className="font-medium text-primary hover:underline"
                >
                  Open Needs Review
                </Link>
                <Link
                  to="/advanced/overview"
                  className="text-muted-foreground hover:text-foreground"
                >
                  Full Overview →
                </Link>
              </div>
            </>
          )}
        </div>
      </section>
    </div>
  );
}
