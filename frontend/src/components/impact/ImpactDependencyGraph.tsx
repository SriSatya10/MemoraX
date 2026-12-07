import { useEffect, useMemo, useState } from "react";
import {
  Background,
  Controls,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  type Edge,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { GitFork, Info, MousePointerClick } from "lucide-react";

import type {
  EdgeRecord,
  ImpactClassification,
  ImpactedNode,
  IngestResponse,
  IntegrityState,
  MemoryDependenciesResponse,
  MemoryRecord,
} from "@/api/types";
import { StateBanner } from "@/components/shared/StateBanner";
import { IntegrityBadge } from "@/components/shared/StatusBadges";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { formatShortId } from "@/lib/format";
import { cn } from "@/lib/utils";

export type FlowNodeRole = "TARGET" | "DIRECT" | "TRANSITIVE" | "UPSTREAM";

export interface ImpactNodeData extends Record<string, unknown> {
  role: FlowNodeRole;
  lineageId: string;
  memoryId?: string;
  subject: string;
  predicate: string;
  objectValue: string;
  hopDistance: number;
  relationType?: string;
  predictedIntegrity?: IntegrityState;
  impactType?: ImpactClassification;
  impactFlags?: ImpactClassification[];
  reason: string;
}

type ImpactFlowNode = Node<ImpactNodeData, "impactNode">;

function ImpactNodeRenderer({ data, selected }: NodeProps<ImpactFlowNode>) {
  const roleStyles: Record<FlowNodeRole, string> = {
    TARGET: "border-primary/80 bg-slate-900 shadow-md shadow-sky-950/50",
    DIRECT: "border-amber-400/70 bg-slate-900/95",
    TRANSITIVE: "border-slate-500/70 bg-slate-900/90",
    UPSTREAM: "border-emerald-500/50 bg-slate-900/90",
  };

  const roleBadgeLabel: Record<FlowNodeRole, string> = {
    TARGET: "Changing This",
    DIRECT: "Directly Affected",
    TRANSITIVE: `Indirect (${data.hopDistance} steps)`,
    UPSTREAM: "Relies On",
  };

  const specialFlags = (data.impactFlags ?? []).filter(
    (flag) => flag !== "DIRECT" && flag !== "TRANSITIVE",
  );

  const flagLabels: Record<string, string> = {
    NEEDS_REVIEW: "Needs Check",
    CONTEXT_CONFLICT: "Scope Overlap",
    TEMPORAL_CONFLICT: "Time Overlap",
  };

  return (
    <div
      className={cn(
        "w-64 rounded-lg border-2 px-3 py-2.5 text-left transition-all",
        roleStyles[data.role],
        selected && "ring-2 ring-primary ring-offset-2 ring-offset-slate-950",
      )}
    >
      <Handle
        type="target"
        position={Position.Left}
        className="!h-2.5 !w-2.5 !border-slate-900 !bg-sky-400"
      />
      <div className="space-y-1.5">
        <div className="flex items-center justify-between gap-1.5">
          <span
            className={cn(
              "rounded px-1.5 py-0.5 text-[10px] font-semibold tracking-wide",
              data.role === "TARGET" && "bg-primary/20 text-primary",
              data.role === "DIRECT" && "bg-amber-500/20 text-amber-300",
              data.role === "TRANSITIVE" && "bg-slate-700/80 text-slate-200",
              data.role === "UPSTREAM" && "bg-emerald-500/20 text-emerald-300",
            )}
          >
            {roleBadgeLabel[data.role]}
          </span>
          {data.predictedIntegrity && (
            <IntegrityBadge state={data.predictedIntegrity} />
          )}
        </div>

        <div>
          <p className="truncate font-mono text-[11px] text-primary">
            {data.subject}.{data.predicate}
          </p>
          <p className="truncate text-xs font-semibold text-foreground">
            {data.objectValue}
          </p>
        </div>

        {specialFlags.length > 0 && (
          <div className="flex flex-wrap gap-1 pt-0.5">
            {specialFlags.map((flag) => (
              <span
                key={flag}
                className={cn(
                  "rounded border px-1.5 py-0.5 text-[10px]",
                  flag === "NEEDS_REVIEW" &&
                    "border-orange-500/40 bg-orange-500/15 text-orange-300",
                  flag === "CONTEXT_CONFLICT" &&
                    "border-amber-500/40 bg-amber-500/15 text-amber-300",
                  flag === "TEMPORAL_CONFLICT" &&
                    "border-rose-500/40 bg-rose-500/15 text-rose-300",
                )}
              >
                {flagLabels[flag] ?? flag}
              </span>
            ))}
          </div>
        )}
      </div>
      <Handle
        type="source"
        position={Position.Right}
        className="!h-2.5 !w-2.5 !border-slate-900 !bg-sky-400"
      />
    </div>
  );
}

const NODE_TYPES = {
  impactNode: ImpactNodeRenderer,
};

const ROLE_LABELS: Record<FlowNodeRole, string> = {
  TARGET: "Changing This",
  DIRECT: "Directly Affected",
  TRANSITIVE: "Indirectly Affected",
  UPSTREAM: "Relies On",
};

const RELATION_LABELS: Record<string, string> = {
  DEPENDS_ON: "relies on",
  DERIVED_FROM: "derived from",
  VALIDATES: "checks",
};

interface ImpactDependencyGraphProps {
  result: IngestResponse;
  dependencyDetails: Record<string, MemoryDependenciesResponse>;
  knownMemories?: MemoryRecord[];
}

export function ImpactDependencyGraph({
  result,
  dependencyDetails,
  knownMemories = [],
}: ImpactDependencyGraphProps) {
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);

  const { nodes, edges, nodeDataMap } = useMemo(() => {
    const memoryByLineageId = new Map<string, MemoryRecord>();
    for (const mem of knownMemories) {
      if (!memoryByLineageId.has(mem.lineage_id)) {
        memoryByLineageId.set(mem.lineage_id, mem);
      }
    }

    const targetNodeId = result.lineage_id || "proposed-target";
    const impacted = result.impact_report.impacted_memories;
    const maxDependentHop = impacted.reduce(
      (max, item) => Math.max(max, item.hop_distance),
      0,
    );

    const nodeMap = new Map<string, ImpactNodeData>();

    const targetData: ImpactNodeData = {
      role: "TARGET",
      lineageId: result.lineage_id ?? "new-proposed-lineage",
      memoryId: result.memory_id ?? undefined,
      subject: result.extracted_claim.subject,
      predicate: result.extracted_claim.predicate,
      objectValue: result.extracted_claim.object_value,
      hopDistance: 0,
      reason: `Testing change to ${result.extracted_claim.subject}.${result.extracted_claim.predicate} with value "${result.extracted_claim.object_value}".`,
    };
    nodeMap.set(targetNodeId, targetData);

    // Group dependent nodes by hop distance for clean left-to-right column placement
    const hopGroups = new Map<number, ImpactedNode[]>();
    for (const dep of impacted) {
      const role: FlowNodeRole =
        dep.hop_distance <= 1 ? "DIRECT" : "TRANSITIVE";
      nodeMap.set(dep.lineage_id, {
        role,
        lineageId: dep.lineage_id,
        memoryId: dep.memory_id,
        subject: dep.subject,
        predicate: dep.predicate,
        objectValue: dep.object_value,
        hopDistance: dep.hop_distance,
        relationType: dep.relation_type,
        predictedIntegrity: dep.predicted_integrity,
        impactType: dep.impact_type,
        impactFlags: dep.impact_flags,
        reason: dep.reason,
      });
      const existing = hopGroups.get(dep.hop_distance) ?? [];
      existing.push(dep);
      hopGroups.set(dep.hop_distance, existing);
    }

    // Include declared upstream dependencies from outgoing edges or claim.depends_on
    const targetDeps = result.lineage_id
      ? dependencyDetails[result.lineage_id]
      : undefined;
    const upstreamNodes: ImpactNodeData[] = [];

    if (targetDeps && targetDeps.outgoing_edges.length > 0) {
      for (const edge of targetDeps.outgoing_edges) {
        if (!nodeMap.has(edge.to_lineage_id)) {
          const resolvedUpstream = memoryByLineageId.get(edge.to_lineage_id);
          const relLabel =
            RELATION_LABELS[edge.relation_type] ?? edge.relation_type;
          const upstreamData: ImpactNodeData = resolvedUpstream
            ? {
                role: "UPSTREAM",
                lineageId: edge.to_lineage_id,
                memoryId: resolvedUpstream.memory_id,
                subject: resolvedUpstream.subject,
                predicate: resolvedUpstream.predicate,
                objectValue: resolvedUpstream.object_value,
                hopDistance: 0,
                relationType: edge.relation_type,
                reason: `${result.extracted_claim.subject}.${result.extracted_claim.predicate} ${relLabel} ${resolvedUpstream.subject}.${resolvedUpstream.predicate} (currently "${resolvedUpstream.object_value}").`,
              }
            : {
                role: "UPSTREAM",
                lineageId: edge.to_lineage_id,
                subject: "Linked Fact",
                predicate: formatShortId(edge.to_lineage_id),
                objectValue: relLabel,
                hopDistance: 0,
                relationType: edge.relation_type,
                reason: `${result.extracted_claim.subject}.${result.extracted_claim.predicate} ${relLabel} this fact.`,
              };
          nodeMap.set(edge.to_lineage_id, upstreamData);
          upstreamNodes.push(upstreamData);
        }
      }
    } else if (result.extracted_claim.depends_on.length > 0) {
      result.extracted_claim.depends_on.forEach((depRef, idx) => {
        const upId = `declared-upstream-${idx}-${depRef.subject}.${depRef.predicate}`;
        const relLabel =
          RELATION_LABELS[depRef.relation_type] ?? depRef.relation_type;
        const upstreamData: ImpactNodeData = {
          role: "UPSTREAM",
          lineageId: upId,
          subject: depRef.subject,
          predicate: depRef.predicate,
          objectValue: relLabel,
          hopDistance: 0,
          relationType: depRef.relation_type,
          reason: `${result.extracted_claim.subject}.${result.extracted_claim.predicate} ${relLabel} ${depRef.subject}.${depRef.predicate}.`,
        };
        nodeMap.set(upId, upstreamData);
        upstreamNodes.push(upstreamData);
      });
    }

    // Position nodes: highest hop dependents at x=0, decreasing hop moving right toward target,
    // and upstream declared dependencies to the right of target so every edge flows Left -> Right.
    const xSpacing = 330;
    const ySpacing = 145;
    const builtNodes: ImpactFlowNode[] = [];

    const sortedHops = Array.from(hopGroups.keys()).sort((a, b) => b - a);
    for (const hop of sortedHops) {
      const items = hopGroups.get(hop) ?? [];
      const colIndex = maxDependentHop - hop;
      items.forEach((item, idx) => {
        const data = nodeMap.get(item.lineage_id)!;
        builtNodes.push({
          id: item.lineage_id,
          type: "impactNode",
          position: { x: colIndex * xSpacing, y: idx * ySpacing },
          data,
        });
      });
    }

    const targetCol = maxDependentHop;
    const maxColumnSize = Math.max(
      1,
      ...Array.from(hopGroups.values()).map((items) => items.length),
    );
    const targetY = ((maxColumnSize - 1) * ySpacing) / 2;

    builtNodes.push({
      id: targetNodeId,
      type: "impactNode",
      position: { x: targetCol * xSpacing, y: targetY },
      data: targetData,
    });

    upstreamNodes.forEach((up, idx) => {
      const nodeId = up.lineageId;
      builtNodes.push({
        id: nodeId,
        type: "impactNode",
        position: { x: (targetCol + 1) * xSpacing, y: idx * ySpacing },
        data: up,
      });
    });

    // Build exact directed edges: source = dependent (from_lineage_id) -> target = dependency (to_lineage_id)
    const builtEdges: Edge[] = [];
    const seenEdgeKeys = new Set<string>();

    const pushEdge = (
      fromId: string,
      toId: string,
      relationType: string,
      isDirectToTarget: boolean,
    ) => {
      if (!nodeMap.has(fromId) || !nodeMap.has(toId)) {
        return;
      }
      const key = `${fromId}->${toId}:${relationType}`;
      if (seenEdgeKeys.has(key)) {
        return;
      }
      seenEdgeKeys.add(key);
      builtEdges.push({
        id: key,
        source: fromId,
        target: toId,
        label: RELATION_LABELS[relationType] ?? relationType,
        animated: isDirectToTarget,
        markerEnd: {
          type: MarkerType.ArrowClosed,
          color: isDirectToTarget ? "#f59e0b" : "#38bdf8",
        },
        style: {
          stroke: isDirectToTarget ? "#f59e0b" : "#64748b",
          strokeWidth: isDirectToTarget ? 2 : 1.5,
        },
        labelStyle: {
          fill: "#cbd5e1",
          fontSize: 10,
          fontFamily: "JetBrains Mono, monospace",
        },
        labelBgStyle: {
          fill: "#0f172a",
          fillOpacity: 0.9,
        },
        labelBgPadding: [4, 2],
      });
    };

    // Collect real EdgeRecords from fetched dependency endpoints
    const collectedEdges: EdgeRecord[] = [];
    Object.values(dependencyDetails).forEach((detail) => {
      collectedEdges.push(...detail.incoming_edges, ...detail.outgoing_edges);
    });

    for (const edge of collectedEdges) {
      if (!edge.active) {
        continue;
      }
      pushEdge(
        edge.from_lineage_id,
        edge.to_lineage_id,
        edge.relation_type,
        edge.to_lineage_id === targetNodeId,
      );
    }

    // Direct hop=1 guarantee from ImpactReport when incoming_edges are unavailable
    for (const dep of impacted) {
      if (dep.hop_distance === 1 && result.lineage_id) {
        pushEdge(
          dep.lineage_id,
          result.lineage_id,
          dep.relation_type,
          true,
        );
      }
    }

    // Proposed new claim outgoing declared dependencies
    if (!targetDeps && result.extracted_claim.depends_on.length > 0) {
      upstreamNodes.forEach((up) => {
        pushEdge(targetNodeId, up.lineageId, up.relationType ?? "DEPENDS_ON", false);
      });
    }

    return { nodes: builtNodes, edges: builtEdges, nodeDataMap: nodeMap };
  }, [result, dependencyDetails, knownMemories]);

  useEffect(() => {
    setSelectedNodeId(result.lineage_id || "proposed-target");
  }, [result]);

  const selectedData =
    (selectedNodeId ? nodeDataMap.get(selectedNodeId) : null) ??
    nodeDataMap.get(result.lineage_id || "proposed-target") ??
    null;

  const hasDependents = result.impact_report.impacted_memories.length > 0;
  const hasUpstream = nodes.some((n) => n.data.role === "UPSTREAM");

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <CardTitle className="flex items-center gap-2">
              <GitFork className="h-4 w-4 text-primary" />
              How Facts Connect
            </CardTitle>
            <p className="mt-1 text-xs text-muted-foreground">
              Arrows point from a dependent fact to what it relies on. Click any
              card to inspect it.
            </p>
          </div>
          <div className="flex flex-wrap gap-1.5 text-[11px]">
            <Badge variant="default">Changing This</Badge>
            <Badge variant="quarantined">Directly Affected</Badge>
            <Badge variant="secondary">Indirectly Affected</Badge>
            <Badge variant="active">Relies On</Badge>
          </div>
        </div>
      </CardHeader>

      <CardContent className="space-y-4">
        {!hasDependents && !hasUpstream && (
          <StateBanner
            tone="info"
            title="No linked facts affected"
            description={
              result.impact_report.unaffected_lineages.length > 0
                ? `${result.impact_report.unaffected_lineages.length} linked fact(s) were checked and are unaffected (different scope or time).`
                : "No linked facts are connected to this one."
            }
          />
        )}

        <div className="grid gap-4 xl:grid-cols-12">
          <div className="xl:col-span-8 h-[360px] rounded-lg border border-border bg-slate-950/90 overflow-hidden">
            <ReactFlow
              nodes={nodes}
              edges={edges}
              nodeTypes={NODE_TYPES}
              fitView
              fitViewOptions={{ padding: 0.35 }}
              onNodeClick={(_, node) => setSelectedNodeId(node.id)}
              proOptions={{ hideAttribution: true }}
            >
              <Background color="#1e293b" gap={20} size={1} />
              <Controls className="!bg-slate-900 !border-slate-700 [&>button]:!bg-slate-900 [&>button]:!border-slate-700 [&>button]:!text-slate-200" />
            </ReactFlow>
          </div>

          <div className="xl:col-span-4 space-y-3">
            <div className="rounded-lg border border-border bg-background/60 p-4 space-y-3 text-xs">
              <div className="flex items-center justify-between border-b border-border pb-2">
                <span className="flex items-center gap-1.5 font-semibold text-foreground">
                  <MousePointerClick className="h-4 w-4 text-primary" />
                  Selected Fact
                </span>
                {selectedData && (
                  <Badge variant="outline" className="text-[11px]">
                    {ROLE_LABELS[selectedData.role]}
                  </Badge>
                )}
              </div>

              {!selectedData ? (
                <p className="text-muted-foreground">
                  Click any card in the graph to see how it connects.
                </p>
              ) : (
                <div className="space-y-2.5">
                  <div>
                    <p className="font-mono text-primary">
                      {selectedData.subject}.{selectedData.predicate}
                    </p>
                    <p className="mt-0.5 text-sm font-semibold text-foreground break-words">
                      {selectedData.objectValue}
                    </p>
                  </div>

                  {selectedData.predictedIntegrity && (
                    <div className="flex items-center gap-2">
                      <span className="text-muted-foreground">
                        After This Change:
                      </span>
                      <IntegrityBadge state={selectedData.predictedIntegrity} />
                    </div>
                  )}

                  <div className="rounded border border-border/80 bg-surface p-2.5 text-muted-foreground leading-relaxed">
                    {selectedData.reason}
                  </div>

                  <details className="text-[11px] text-muted-foreground">
                    <summary className="cursor-pointer hover:text-foreground">
                      Technical IDs
                    </summary>
                    <div className="mt-1.5 space-y-1 font-mono">
                      <div className="break-all">
                        lineage: {selectedData.lineageId}
                      </div>
                      {selectedData.memoryId && (
                        <div className="break-all">
                          memory: {selectedData.memoryId}
                        </div>
                      )}
                    </div>
                  </details>
                </div>
              )}
            </div>

            <div className="flex items-start gap-2 rounded-md border border-border bg-surface/70 p-3 text-[11px] text-muted-foreground">
              <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-primary" />
              <span>
                Preview only — MemoraX flags affected facts for human review
                without overwriting anything automatically.
              </span>
            </div>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

