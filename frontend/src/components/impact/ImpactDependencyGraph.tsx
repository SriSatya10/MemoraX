import { useEffect, useMemo, useState } from "react";
import {
  Background,
  Controls,
  Handle,
  MarkerType,
  MiniMap,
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
    TARGET: "PROPOSED CHANGE",
    DIRECT: `DIRECT (HOP ${data.hopDistance})`,
    TRANSITIVE: `TRANSITIVE (HOP ${data.hopDistance})`,
    UPSTREAM: "DECLARED UPSTREAM",
  };

  const specialFlags = (data.impactFlags ?? []).filter(
    (flag) => flag !== "DIRECT" && flag !== "TRANSITIVE",
  );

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
              "rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wide",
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
                  "rounded border px-1.5 py-0.5 font-mono text-[9px]",
                  flag === "NEEDS_REVIEW" &&
                    "border-orange-500/40 bg-orange-500/15 text-orange-300",
                  flag === "CONTEXT_CONFLICT" &&
                    "border-amber-500/40 bg-amber-500/15 text-amber-300",
                  flag === "TEMPORAL_CONFLICT" &&
                    "border-rose-500/40 bg-rose-500/15 text-rose-300",
                )}
              >
                {flag}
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

interface ImpactDependencyGraphProps {
  result: IngestResponse;
  dependencyDetails: Record<string, MemoryDependenciesResponse>;
}

export function ImpactDependencyGraph({
  result,
  dependencyDetails,
}: ImpactDependencyGraphProps) {
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);

  const { nodes, edges, nodeDataMap } = useMemo(() => {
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
      reason: `Proposed ${result.decision} simulation on ${result.extracted_claim.subject}.${result.extracted_claim.predicate} -> "${result.extracted_claim.object_value}" (${result.explanation.bitemporal_action}).`,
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
          const upstreamData: ImpactNodeData = {
            role: "UPSTREAM",
            lineageId: edge.to_lineage_id,
            subject: "Upstream Lineage",
            predicate: formatShortId(edge.to_lineage_id),
            objectValue: edge.relation_type,
            hopDistance: 0,
            relationType: edge.relation_type,
            reason: `Target lineage declares ${edge.relation_type} -> ${edge.to_lineage_id}.`,
          };
          nodeMap.set(edge.to_lineage_id, upstreamData);
          upstreamNodes.push(upstreamData);
        }
      }
    } else if (result.extracted_claim.depends_on.length > 0) {
      result.extracted_claim.depends_on.forEach((depRef, idx) => {
        const upId = `declared-upstream-${idx}-${depRef.subject}.${depRef.predicate}`;
        const upstreamData: ImpactNodeData = {
          role: "UPSTREAM",
          lineageId: upId,
          subject: depRef.subject,
          predicate: depRef.predicate,
          objectValue: depRef.relation_type,
          hopDistance: 0,
          relationType: depRef.relation_type,
          reason: `Proposed claim declares ${depRef.relation_type} -> ${depRef.subject}.${depRef.predicate}.`,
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
        label: relationType,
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
  }, [result, dependencyDetails]);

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
              Dependency Impact Graph
            </CardTitle>
            <p className="mt-1 text-xs text-muted-foreground">
              Directional edges point from dependent to dependency (
              <code className="font-mono text-slate-200">
                Dependent --[relation_type]--&gt; Dependency
              </code>
              ); reverse traversal surfaces downstream dependents that need
              review.
            </p>
          </div>
          <div className="flex flex-wrap gap-1.5 text-[11px]">
            <Badge variant="default" className="font-mono">
              Target Proposal
            </Badge>
            <Badge variant="quarantined" className="font-mono">
              Direct (Hop 1)
            </Badge>
            <Badge variant="secondary" className="font-mono">
              Transitive (Hop ≥ 2)
            </Badge>
          </div>
        </div>
      </CardHeader>

      <CardContent className="space-y-4">
        {!hasDependents && !hasUpstream && (
          <StateBanner
            tone="info"
            title="No downstream dependents or declared dependencies impacted"
            description={
              result.impact_report.unaffected_lineages.length > 0
                ? `${result.impact_report.unaffected_lineages.length} downstream lineage(s) were evaluated and marked unaffected due to disjoint context or non-overlapping valid intervals.`
                : "No registered dependency edges link to this claim in the repository."
            }
          />
        )}

        <div className="grid gap-4 xl:grid-cols-12">
          <div className="xl:col-span-8 h-[420px] rounded-lg border border-border bg-slate-950/90 overflow-hidden">
            <ReactFlow
              nodes={nodes}
              edges={edges}
              nodeTypes={NODE_TYPES}
              fitView
              fitViewOptions={{ padding: 0.25 }}
              onNodeClick={(_, node) => setSelectedNodeId(node.id)}
              proOptions={{ hideAttribution: true }}
            >
              <Background color="#1e293b" gap={20} size={1} />
              <Controls className="!bg-slate-900 !border-slate-700 [&>button]:!bg-slate-900 [&>button]:!border-slate-700 [&>button]:!text-slate-200" />
              <MiniMap
                pannable
                zoomable
                className="!bg-slate-900 !border-slate-700"
                nodeColor={(node) => {
                  const role = (node.data as ImpactNodeData)?.role;
                  if (role === "TARGET") return "#38bdf8";
                  if (role === "DIRECT") return "#f59e0b";
                  if (role === "UPSTREAM") return "#10b981";
                  return "#64748b";
                }}
              />
            </ReactFlow>
          </div>

          <div className="xl:col-span-4 space-y-3">
            <div className="rounded-lg border border-border bg-background/60 p-4 space-y-3 text-xs">
              <div className="flex items-center justify-between border-b border-border pb-2">
                <span className="flex items-center gap-1.5 font-semibold text-foreground">
                  <MousePointerClick className="h-4 w-4 text-primary" />
                  Selected Node Details
                </span>
                {selectedData && (
                  <Badge variant="outline" className="font-mono text-[10px]">
                    {selectedData.role}
                  </Badge>
                )}
              </div>

              {!selectedData ? (
                <p className="text-muted-foreground">
                  Click any node in the graph to inspect its impact flags,
                  existing value, and rationale.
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
                        Predicted Integrity:
                      </span>
                      <IntegrityBadge state={selectedData.predictedIntegrity} />
                    </div>
                  )}

                  {selectedData.impactFlags &&
                    selectedData.impactFlags.length > 0 && (
                      <div className="space-y-1">
                        <p className="text-[11px] text-muted-foreground">
                          Returned Impact Classifications:
                        </p>
                        <div className="flex flex-wrap gap-1">
                          {selectedData.impactFlags.map((flag) => (
                            <Badge
                              key={flag}
                              variant="secondary"
                              className="font-mono text-[10px]"
                            >
                              {flag}
                            </Badge>
                          ))}
                        </div>
                      </div>
                    )}

                  <div className="rounded border border-border/80 bg-surface p-2.5 text-muted-foreground leading-relaxed">
                    {selectedData.reason}
                  </div>

                  <div className="space-y-1 font-mono text-[11px] text-muted-foreground">
                    <div className="break-all">
                      lineage: {selectedData.lineageId}
                    </div>
                    {selectedData.memoryId && (
                      <div className="break-all">
                        memory: {selectedData.memoryId}
                      </div>
                    )}
                  </div>
                </div>
              )}
            </div>

            <div className="flex items-start gap-2 rounded-md border border-border bg-surface/70 p-3 text-[11px] text-muted-foreground">
              <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-primary" />
              <span>
                Edges reflect explicitly declared{" "}
                <code className="font-mono">depends_on</code> /{" "}
                <code className="font-mono">DERIVED_FROM</code> /{" "}
                <code className="font-mono">VALIDATES</code> declarations, not
                discovered causality.{" "}
                <code className="font-mono">NEEDS_RECHECK</code> never invents
                replacement values or auto-repairs dependents.
              </span>
            </div>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

