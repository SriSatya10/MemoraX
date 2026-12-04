import { useMemo, useState } from "react";
import { CalendarClock, Clock } from "lucide-react";

import type { MemoryEventRecord, MemoryRecord, MemoryStatus } from "@/api/types";
import { StateBanner } from "@/components/shared/StateBanner";
import {
  DecisionBadge,
  EventTypeBadge,
  IntegrityBadge,
  MemoryStatusBadge,
} from "@/components/shared/StatusBadges";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { formatConfidence, formatShortId, formatUtcTimestamp } from "@/lib/format";
import { cn } from "@/lib/utils";

interface BitemporalMatrixViewProps {
  lineageId: string;
  revisions: MemoryRecord[];
  events: MemoryEventRecord[];
  queryMarker?: { worldTime: string; knowledgeTime: string } | null;
}

const STATUS_FILL: Record<MemoryStatus, { fill: string; stroke: string }> = {
  ACTIVE: { fill: "rgba(16, 185, 129, 0.22)", stroke: "#34d399" },
  SUPERSEDED: { fill: "rgba(148, 163, 184, 0.16)", stroke: "#94a3b8" },
  QUARANTINED: { fill: "rgba(245, 158, 11, 0.20)", stroke: "#fbbf24" },
  REVERTED: { fill: "rgba(244, 63, 94, 0.18)", stroke: "#fb7185" },
};

function formatAxisLabel(ms: number): string {
  const iso = new Date(ms).toISOString();
  return `${iso.slice(5, 10)} ${iso.slice(11, 16)}Z`;
}

export function BitemporalMatrixView({
  lineageId,
  revisions,
  events,
  queryMarker,
}: BitemporalMatrixViewProps) {
  const [selectedSliceId, setSelectedSliceId] = useState<string | null>(null);

  const chart = useMemo(() => {
    if (revisions.length === 0) {
      return null;
    }

    const validTimestamps: number[] = [];
    const txTimestamps: number[] = [];

    for (const r of revisions) {
      validTimestamps.push(Date.parse(r.valid_from));
      if (r.valid_to) {
        validTimestamps.push(Date.parse(r.valid_to));
      }
      txTimestamps.push(Date.parse(r.tx_from));
      if (r.tx_to) {
        txTimestamps.push(Date.parse(r.tx_to));
      }
    }

    if (queryMarker) {
      const qW = Date.parse(queryMarker.worldTime);
      const qK = Date.parse(queryMarker.knowledgeTime);
      if (!Number.isNaN(qW)) validTimestamps.push(qW);
      if (!Number.isNaN(qK)) txTimestamps.push(qK);
    }

    const rawVMin = Math.min(...validTimestamps);
    const rawVMax = Math.max(...validTimestamps);
    const rawTMin = Math.min(...txTimestamps);
    const rawTMax = Math.max(...txTimestamps);

    const vSpan = Math.max(rawVMax - rawVMin, 3600 * 1000 * 12);
    const tSpan = Math.max(rawTMax - rawTMin, 3600 * 1000 * 12);

    const vMin = rawVMin - vSpan * 0.05;
    const vBoundedMax = rawVMax + vSpan * 0.12;
    const tMin = rawTMin - tSpan * 0.05;
    const tBoundedMax = rawTMax + tSpan * 0.12;

    const svgWidth = 760;
    const svgHeight = 360;
    const padLeft = 108;
    const padRight = 84; // reserved for +∞ Open World-Time zone
    const padTop = 44; // reserved for +∞ Open Knowledge-Time zone
    const padBottom = 46;

    const boundedWidth = svgWidth - padLeft - padRight;
    const boundedHeight = svgHeight - padTop - padBottom;
    const openRightX = svgWidth - 18;
    const openTopY = 12;

    const mapX = (ms: number) =>
      padLeft + ((ms - vMin) / (vBoundedMax - vMin)) * boundedWidth;
    // Higher tx_from sits higher visually (toward top +∞ zone)
    const mapY = (ms: number) =>
      padTop +
      boundedHeight -
      ((ms - tMin) / (tBoundedMax - tMin)) * boundedHeight;

    const rects = revisions.map((r) => {
      const x1 = mapX(Date.parse(r.valid_from));
      const x2 = r.valid_to ? mapX(Date.parse(r.valid_to)) : openRightX;
      const yBottom = mapY(Date.parse(r.tx_from));
      const yTop = r.tx_to ? mapY(Date.parse(r.tx_to)) : openTopY;

      return {
        record: r,
        x: Math.min(x1, x2),
        y: Math.min(yTop, yBottom),
        width: Math.max(Math.abs(x2 - x1), 10),
        height: Math.max(Math.abs(yBottom - yTop), 14),
        openValid: !r.valid_to,
        openTx: !r.tx_to,
      };
    });

    const queryPoint =
      queryMarker &&
      !Number.isNaN(Date.parse(queryMarker.worldTime)) &&
      !Number.isNaN(Date.parse(queryMarker.knowledgeTime))
        ? {
            x: Math.min(Math.max(mapX(Date.parse(queryMarker.worldTime)), padLeft), openRightX),
            y: Math.max(Math.min(mapY(Date.parse(queryMarker.knowledgeTime)), padTop + boundedHeight), openTopY),
          }
        : null;

    return {
      svgWidth,
      svgHeight,
      padLeft,
      padRight,
      padTop,
      padBottom,
      boundedWidth,
      boundedHeight,
      openRightX,
      openTopY,
      vTicks: [vMin, (vMin + vBoundedMax) / 2, vBoundedMax],
      tTicks: [tMin, (tMin + tBoundedMax) / 2, tBoundedMax],
      mapX,
      mapY,
      rects,
      queryPoint,
    };
  }, [revisions, queryMarker]);

  const activeSlice = useMemo(() => {
    if (revisions.length === 0) return null;
    if (selectedSliceId) {
      const found = revisions.find((r) => r.memory_id === selectedSliceId);
      if (found) return found;
    }
    return (
      revisions.find((r) => r.status === "ACTIVE" && !r.tx_to) ??
      revisions[revisions.length - 1]
    );
  }, [revisions, selectedSliceId]);

  if (revisions.length === 0) {
    return (
      <StateBanner
        tone="info"
        title="No bitemporal slices returned"
        description={`Lineage ${lineageId} currently has no revision records.`}
      />
    );
  }

  return (
    <div className="space-y-6">
      {/* 2D World Time x Knowledge Time Plane */}
      {chart && (
        <Card>
          <CardHeader className="pb-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <CardTitle className="flex items-center gap-2">
                  <CalendarClock className="h-4 w-4 text-primary" />
                  Bitemporal Coordinate Plane (World Time × Knowledge Time)
                </CardTitle>
                <CardDescription>
                  Each slice spans a half-open rectangle{" "}
                  <code className="font-mono text-xs">
                    [valid_from, valid_to) × [tx_from, tx_to)
                  </code>
                  . Dashed borders extending into the{" "}
                  <code className="font-mono text-xs">+∞ Open</code> band
                  represent unbounded (<code className="font-mono">null</code>)
                  upper bounds.
                </CardDescription>
              </div>
              <Badge variant="outline" className="font-mono">
                {revisions.length} revision slice(s)
              </Badge>
            </div>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="w-full overflow-x-auto rounded-lg border border-border bg-slate-950/85 p-3">
              <svg
                viewBox={`0 0 ${chart.svgWidth} ${chart.svgHeight}`}
                className="min-w-[640px] w-full h-auto"
                role="img"
                aria-label="Bitemporal plane plotting World Time on X-axis against Knowledge Time on Y-axis"
              >
                {/* Open-ended +∞ shading zones */}
                <rect
                  x={chart.padLeft + chart.boundedWidth}
                  y={chart.openTopY}
                  width={chart.openRightX - (chart.padLeft + chart.boundedWidth)}
                  height={chart.padTop - chart.openTopY + chart.boundedHeight}
                  fill="rgba(56, 189, 248, 0.05)"
                />
                <rect
                  x={chart.padLeft}
                  y={chart.openTopY}
                  width={chart.boundedWidth}
                  height={chart.padTop - chart.openTopY}
                  fill="rgba(56, 189, 248, 0.05)"
                />

                {/* Gridlines */}
                {chart.vTicks.map((tick) => {
                  const x = chart.mapX(tick);
                  return (
                    <g key={`v-${tick}`}>
                      <line
                        x1={x}
                        y1={chart.openTopY}
                        x2={x}
                        y2={chart.padTop + chart.boundedHeight}
                        stroke="#1e293b"
                        strokeDasharray="3 3"
                      />
                      <text
                        x={x}
                        y={chart.svgHeight - 24}
                        textAnchor="middle"
                        fill="#94a3b8"
                        fontSize={10}
                        fontFamily="JetBrains Mono, monospace"
                      >
                        {formatAxisLabel(tick)}
                      </text>
                    </g>
                  );
                })}

                {chart.tTicks.map((tick) => {
                  const y = chart.mapY(tick);
                  return (
                    <g key={`t-${tick}`}>
                      <line
                        x1={chart.padLeft}
                        y1={y}
                        x2={chart.openRightX}
                        y2={y}
                        stroke="#1e293b"
                        strokeDasharray="3 3"
                      />
                      <text
                        x={chart.padLeft - 8}
                        y={y + 3}
                        textAnchor="end"
                        fill="#94a3b8"
                        fontSize={10}
                        fontFamily="JetBrains Mono, monospace"
                      >
                        {formatAxisLabel(tick)}
                      </text>
                    </g>
                  );
                })}

                {/* +∞ axis annotations */}
                <text
                  x={chart.padLeft - 8}
                  y={chart.openTopY + 12}
                  textAnchor="end"
                  fill="#38bdf8"
                  fontSize={10}
                  fontWeight={600}
                  fontFamily="JetBrains Mono, monospace"
                >
                  +∞ (Open Tx)
                </text>
                <text
                  x={chart.openRightX}
                  y={chart.svgHeight - 24}
                  textAnchor="end"
                  fill="#38bdf8"
                  fontSize={10}
                  fontWeight={600}
                  fontFamily="JetBrains Mono, monospace"
                >
                  +∞ (Open Valid)
                </text>

                {/* Axis Titles */}
                <text
                  x={chart.padLeft + chart.boundedWidth / 2}
                  y={chart.svgHeight - 6}
                  textAnchor="middle"
                  fill="#cbd5e1"
                  fontSize={11}
                  fontWeight={600}
                >
                  World Time [valid_from, valid_to) — Reality
                </text>
                <text
                  x={16}
                  y={chart.padTop + chart.boundedHeight / 2}
                  textAnchor="middle"
                  fill="#cbd5e1"
                  fontSize={11}
                  fontWeight={600}
                  transform={`rotate(-90 16 ${chart.padTop + chart.boundedHeight / 2})`}
                >
                  Knowledge Time [tx_from, tx_to) — Belief
                </text>

                {/* Slice Rectangles */}
                {chart.rects.map((item) => {
                  const palette = STATUS_FILL[item.record.status];
                  const isSelected =
                    activeSlice?.memory_id === item.record.memory_id;
                  return (
                    <g
                      key={item.record.memory_id}
                      onClick={() => setSelectedSliceId(item.record.memory_id)}
                      className="cursor-pointer"
                    >
                      <rect
                        x={item.x}
                        y={item.y}
                        width={item.width}
                        height={item.height}
                        rx={4}
                        fill={palette.fill}
                        stroke={palette.stroke}
                        strokeWidth={isSelected ? 2.5 : 1.5}
                        strokeDasharray={
                          item.openValid || item.openTx ? "5 3" : undefined
                        }
                      />
                      {/* Closed lower-left vertex marker [start */}
                      <circle
                        cx={item.x}
                        cy={item.y + item.height}
                        r={3.5}
                        fill={palette.stroke}
                      />
                      <text
                        x={item.x + 8}
                        y={item.y + Math.min(18, item.height / 2 + 4)}
                        fill="#f8fafc"
                        fontSize={11}
                        fontWeight={600}
                        fontFamily="JetBrains Mono, monospace"
                      >
                        {item.record.object_value}
                        {item.openValid || item.openTx ? " → ∞" : ""}
                      </text>
                    </g>
                  );
                })}

                {/* Query Coordinate Crosshair */}
                {chart.queryPoint && (
                  <g>
                    <line
                      x1={chart.queryPoint.x}
                      y1={chart.openTopY}
                      x2={chart.queryPoint.x}
                      y2={chart.padTop + chart.boundedHeight}
                      stroke="#38bdf8"
                      strokeWidth={1.5}
                      strokeDasharray="4 4"
                    />
                    <line
                      x1={chart.padLeft}
                      y1={chart.queryPoint.y}
                      x2={chart.openRightX}
                      y2={chart.queryPoint.y}
                      stroke="#fbbf24"
                      strokeWidth={1.5}
                      strokeDasharray="4 4"
                    />
                    <circle
                      cx={chart.queryPoint.x}
                      cy={chart.queryPoint.y}
                      r={5}
                      fill="#0f172a"
                      stroke="#38bdf8"
                      strokeWidth={2}
                    />
                  </g>
                )}
              </svg>
            </div>

            {activeSlice && (
              <div className="rounded-md border border-border bg-background/60 p-3.5 text-xs space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <span className="font-mono text-primary">
                      {activeSlice.subject}.{activeSlice.predicate}
                    </span>
                    <span className="mx-2 text-muted-foreground">=</span>
                    <span className="font-mono font-semibold text-foreground">
                      {activeSlice.object_value}
                    </span>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    <MemoryStatusBadge status={activeSlice.status} />
                    <IntegrityBadge state={activeSlice.integrity_state} />
                    <Badge variant="outline" className="font-mono">
                      conf: {formatConfidence(activeSlice.confidence)}
                    </Badge>
                  </div>
                </div>
                <div className="grid gap-2 sm:grid-cols-2 font-mono text-[11px] text-muted-foreground">
                  <div>
                    <span className="text-sky-300">World Time:</span> [
                    {formatUtcTimestamp(activeSlice.valid_from)},{" "}
                    {formatUtcTimestamp(activeSlice.valid_to)})
                  </div>
                  <div>
                    <span className="text-amber-300">Knowledge Time:</span> [
                    {formatUtcTimestamp(activeSlice.tx_from)},{" "}
                    {formatUtcTimestamp(activeSlice.tx_to)})
                  </div>
                </div>
              </div>
            )}
          </CardContent>
        </Card>
      )}

      {/* Explicit Dual-Dimension Slice Cards & Events */}
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="flex items-center gap-2 text-sm">
              <Clock className="h-4 w-4 text-primary" />
              Separate World Time vs. Knowledge Time Intervals
            </CardTitle>
            <CardDescription>
              Half-open <code className="font-mono">[start, end)</code>{" "}
              coordinates per stored slice. Null upper bounds remain
              open-ended.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-2.5 max-h-96 overflow-y-auto pr-1">
            {revisions.map((rev) => (
              <button
                key={rev.memory_id}
                type="button"
                onClick={() => setSelectedSliceId(rev.memory_id)}
                className={cn(
                  "w-full text-left rounded-md border border-border bg-background/50 p-3 text-xs space-y-2 transition-colors hover:bg-surface-elevated",
                  activeSlice?.memory_id === rev.memory_id &&
                    "border-primary/60 bg-primary/10",
                )}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-mono font-semibold text-foreground">
                    {rev.object_value}
                  </span>
                  <div className="flex flex-wrap gap-1.5">
                    <MemoryStatusBadge status={rev.status} />
                    <IntegrityBadge state={rev.integrity_state} />
                  </div>
                </div>
                <div className="space-y-1 font-mono text-[11px]">
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded bg-sky-500/10 px-2 py-1 text-sky-200">
                    <span>WORLD [valid_from, valid_to)</span>
                    <span>
                      [{formatUtcTimestamp(rev.valid_from)},{" "}
                      {formatUtcTimestamp(rev.valid_to)})
                    </span>
                  </div>
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded bg-amber-500/10 px-2 py-1 text-amber-200">
                    <span>KNOWLEDGE [tx_from, tx_to)</span>
                    <span>
                      [{formatUtcTimestamp(rev.tx_from)},{" "}
                      {formatUtcTimestamp(rev.tx_to)})
                    </span>
                  </div>
                </div>
                <div className="text-[11px] font-mono text-muted-foreground">
                  slice: {formatShortId(rev.memory_id)}
                </div>
              </button>
            ))}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-sm">
              Lineage Governance Events ({events.length})
            </CardTitle>
            <CardDescription>
              Ordered append-only transitions recording how knowledge evolved.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-2.5 max-h-96 overflow-y-auto pr-1">
            {events.length === 0 ? (
              <StateBanner
                tone="info"
                title="No governance events returned"
                description="This lineage has no recorded ledger events."
              />
            ) : (
              events.map((evt) => (
                <div
                  key={evt.event_id}
                  className="rounded-md border border-border bg-background/50 p-3 text-xs space-y-1.5"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <EventTypeBadge eventType={evt.event_type} />
                      {evt.decision && <DecisionBadge decision={evt.decision} />}
                      {evt.is_reverted && (
                        <Badge variant="reverted" className="font-mono">
                          REVERTED
                        </Badge>
                      )}
                    </div>
                    <span className="font-mono text-[11px] text-muted-foreground">
                      seq #{evt.seq_no ?? "—"}
                    </span>
                  </div>
                  <p className="text-foreground">{evt.reason}</p>
                  <div className="flex flex-wrap justify-between gap-2 font-mono text-[11px] text-muted-foreground">
                    <span>actor: {evt.actor || "system"}</span>
                    <span>{formatUtcTimestamp(evt.created_at)}</span>
                  </div>
                </div>
              ))
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

