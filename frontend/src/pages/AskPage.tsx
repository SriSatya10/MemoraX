import { useState } from "react";
import {
  AlertTriangle,
  ChevronDown,
  History,
  Search,
  ShieldAlert,
} from "lucide-react";
import { Link } from "react-router-dom";

import { normalizeApiError, type ApiError } from "@/api/client";
import { retrieveMemories } from "@/api/endpoints";
import type { RetrieveResponse } from "@/api/types";
import { GlossaryTerm } from "@/components/shared/GlossaryTerm";
import { StateBanner } from "@/components/shared/StateBanner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { formatUtcTimestamp } from "@/lib/format";

export function AskPage() {
  const [query, setQuery] = useState("What Python version does Server A run?");
  const [envFilter, setEnvFilter] = useState<string>("prod");
  const [asOfDate, setAsOfDate] = useState<string>("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [result, setResult] = useState<RetrieveResponse | null>(null);
  const [showHistory, setShowHistory] = useState(false);

  const handleAsk = async (e?: React.FormEvent) => {
    e?.preventDefault();
    setLoading(true);
    setError(null);
    try {
      const asOfIso = asOfDate
        ? new Date(`${asOfDate}T23:59:59Z`).toISOString()
        : undefined;
      const resp = await retrieveMemories({
        query: query.trim() || undefined,
        context: envFilter !== "ANY" ? { env: [envFilter] } : undefined,
        as_of: asOfIso,
        knowledge_time: undefined,
        include_historical: true,
        include_conflicts: true,
        top_k: 10,
      });
      setResult(resp);
    } catch (err) {
      setError(normalizeApiError(err));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="mx-auto max-w-[1100px] space-y-6 py-2">
      <div>
        <h1 className="text-3xl font-bold tracking-tight text-foreground">
          Ask Memory
        </h1>
        <p className="mt-1 text-base text-muted-foreground">
          Search verified facts by question, environment, and date — with source
          proof and held conflicts shown alongside.
        </p>
      </div>

      {/* Search Card */}
      <Card className="rounded-xl border border-border bg-surface">
        <CardContent className="p-6">
          <form onSubmit={(e) => void handleAsk(e)} className="space-y-4">
            <div className="flex flex-col gap-3 sm:flex-row">
              <div className="flex-1">
                <label
                  htmlFor="ask-query-input"
                  className="mb-1.5 block text-sm font-medium text-foreground"
                >
                  What do you want to know?
                </label>
                <Input
                  id="ask-query-input"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="e.g., What Python version does Server A run?"
                  className="h-11 text-base"
                />
              </div>

              <div className="sm:w-48">
                <label
                  htmlFor="ask-env-select"
                  className="mb-1.5 block text-sm font-medium text-foreground"
                >
                  In which environment?
                </label>
                <Select
                  id="ask-env-select"
                  value={envFilter}
                  onChange={(e) => setEnvFilter(e.target.value)}
                  className="h-11"
                >
                  <option value="ANY">Any environment</option>
                  <option value="prod">Production (prod)</option>
                  <option value="staging">Staging (staging)</option>
                  <option value="dev">Development (dev)</option>
                </Select>
              </div>

              <div className="sm:w-44">
                <label
                  htmlFor="ask-date-input"
                  className="mb-1.5 block text-sm font-medium text-foreground"
                >
                  As of date (optional)
                </label>
                <Input
                  id="ask-date-input"
                  type="date"
                  value={asOfDate}
                  onChange={(e) => setAsOfDate(e.target.value)}
                  className="h-11"
                />
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap gap-2 text-xs text-muted-foreground">
                <span>Try:</span>
                {[
                  "What Python version does Server A run?",
                  "AuthService auth_mode",
                  "billing_service",
                ].map((sample) => (
                  <button
                    key={sample}
                    type="button"
                    onClick={() => setQuery(sample)}
                    className="rounded-md border border-border bg-background/60 px-2.5 py-1 hover:border-primary/40 hover:text-foreground"
                  >
                    {sample}
                  </button>
                ))}
              </div>
              <Button type="submit" disabled={loading} size="lg">
                <Search className="h-4 w-4" />
                {loading ? "Searching…" : "Ask Memory"}
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>

      {error && (
        <StateBanner
          tone="error"
          title="Could not search memories"
          description={error.message}
        />
      )}

      {loading && (
        <div className="space-y-4">
          <div className="h-36 animate-pulse rounded-xl border border-border bg-surface" />
          <div className="h-24 animate-pulse rounded-xl border border-border bg-surface" />
        </div>
      )}

      {!loading && result && (
        <div className="space-y-6">
          {/* Unresolved Conflicts Strip */}
          {result.conflicts.length > 0 && (
            <div
              role="region"
              aria-label="Conflicting claims waiting for review"
              className="flex flex-col gap-3 rounded-xl border border-rose-500/40 bg-rose-500/10 p-4 sm:flex-row sm:items-center sm:justify-between"
            >
              <div className="flex items-start gap-3">
                <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-rose-300" />
                <div>
                  <p className="text-sm font-semibold text-rose-200">
                    {result.conflicts.length} conflicting{" "}
                    {result.conflicts.length === 1 ? "claim" : "claims"} waiting
                    for review
                  </p>
                  <p className="text-xs text-rose-200/80">
                    Latest held claim: &ldquo;{result.conflicts[0].raw_statement}
                    &rdquo; ({result.conflicts[0].value})
                  </p>
                </div>
              </div>
              <Button asChild variant="outline" size="sm">
                <Link to="/advanced/review">Open Needs Review</Link>
              </Button>
            </div>
          )}

          {/* Current Answers */}
          {result.answers.length === 0 ? (
            <Card className="rounded-xl border border-border bg-surface p-8 text-center">
              <p className="text-base font-medium text-foreground">
                No matching memories found for this query and environment.
              </p>
              <p className="mt-1 text-sm text-muted-foreground">
                Run the 60-second demo to load sample facts, or add new
                information yourself.
              </p>
              <div className="mt-5 flex justify-center gap-3">
                <Button asChild>
                  <Link to="/demo">Start the demo</Link>
                </Button>
                <Button asChild variant="outline">
                  <Link to="/add">Add Information</Link>
                </Button>
              </div>
            </Card>
          ) : (
            <div className="space-y-4">
              {result.answers.map((ans) => {
                const confPct = Math.round(ans.confidence * 100);
                const envLabel =
                  ans.context.env?.join(", ") || ans.scope_mode.toLowerCase();
                return (
                  <Card
                    key={ans.memory_id}
                    className="rounded-xl border border-border bg-surface"
                  >
                    <CardHeader className="pb-3">
                      <div className="flex flex-wrap items-start justify-between gap-3">
                        <div>
                          <p className="text-xs font-medium uppercase tracking-wider text-primary">
                            {ans.subject} • {ans.predicate.replace(/_/g, " ")}
                          </p>
                          <CardTitle className="mt-1 text-2xl font-bold text-foreground">
                            {ans.value}
                          </CardTitle>
                        </div>
                        <div className="flex flex-wrap items-center gap-2">
                          <Badge variant="active">Current</Badge>
                          <Badge variant="secondary">{envLabel}</Badge>
                        </div>
                      </div>
                    </CardHeader>
                    <CardContent className="space-y-4">
                      <p className="text-sm text-foreground/90">
                        {ans.raw_statement}
                      </p>

                      {/* Amber Stale Dependency Warning */}
                      {(ans.needs_review || ans.stale_dependency) && (
                        <div className="flex items-start gap-2.5 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-200">
                          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-300" />
                          <span>
                            {ans.stale_dependency ??
                              "stale_dependency: An upstream dependency changed; please verify this memory is still valid."}
                          </span>
                        </div>
                      )}

                      {/* Confidence Bar */}
                      <div className="space-y-1">
                        <div className="flex items-center justify-between text-xs">
                          <span className="text-muted-foreground">
                            Trust confidence
                          </span>
                          <span className="font-semibold text-foreground">
                            {confPct}%
                          </span>
                        </div>
                        <div className="h-2 w-full overflow-hidden rounded-full bg-background">
                          <div
                            className="h-full rounded-full bg-emerald-400"
                            style={{ width: `${confPct}%` }}
                          />
                        </div>
                      </div>

                      {/* Provenance & Metadata */}
                      <div className="flex flex-wrap items-center gap-x-5 gap-y-2 border-t border-border pt-3 text-xs text-muted-foreground">
                        <span>
                          <GlossaryTerm
                            term="provenance"
                            label={`Confirmed by ${ans.provenance.independent_groups_count || 1} independent source(s)`}
                          />
                          {ans.provenance.source_names.length > 0 &&
                            ` (${ans.provenance.source_names.join(", ")})`}
                        </span>
                        <span>
                          Valid since {formatUtcTimestamp(ans.valid_from)}
                        </span>
                        {ans.dependency_counts.dependents_count > 0 && (
                          <span>
                            {ans.dependency_counts.dependents_count} system(s)
                            depend on this
                          </span>
                        )}
                      </div>
                      <p className="text-xs text-muted-foreground">
                        {ans.why_ranked}
                      </p>
                    </CardContent>
                  </Card>
                );
              })}
            </div>
          )}

          {/* Collapsed History Section */}
          {result.historical.length > 0 && (
            <div className="rounded-xl border border-border bg-surface">
              <button
                type="button"
                onClick={() => setShowHistory((prev) => !prev)}
                aria-expanded={showHistory}
                className="flex w-full items-center justify-between px-5 py-3.5 text-left text-sm font-semibold text-foreground hover:bg-surface-elevated/60"
              >
                <span className="flex items-center gap-2">
                  <History className="h-4 w-4 text-primary" />
                  History ({result.historical.length} previous{" "}
                  {result.historical.length === 1 ? "version" : "versions"})
                </span>
                <ChevronDown
                  className={`h-4 w-4 transition-transform ${showHistory ? "rotate-180" : ""}`}
                />
              </button>
              {showHistory && (
                <div className="divide-y divide-border border-t border-border px-5 py-2">
                  {result.historical.map((h) => (
                    <div
                      key={h.memory_id}
                      className="flex flex-wrap items-center justify-between gap-2 py-3 text-sm"
                    >
                      <div>
                        <span className="font-semibold text-foreground">
                          {h.value}
                        </span>{" "}
                        <span className="text-muted-foreground">
                          — {h.raw_statement}
                        </span>
                      </div>
                      <span className="text-xs text-muted-foreground">
                        {formatUtcTimestamp(h.valid_from)} →{" "}
                        {h.valid_to ? formatUtcTimestamp(h.valid_to) : "now"}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
