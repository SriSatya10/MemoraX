import type {
  EventType,
  IngestionDecision,
  IntegrityState,
  MemoryStatus,
  RiskLevel,
} from "@/api/types";
import { Badge, type BadgeProps } from "@/components/ui/badge";

const MEMORY_STATUS_VARIANT: Record<MemoryStatus, BadgeProps["variant"]> = {
  ACTIVE: "active",
  SUPERSEDED: "superseded",
  QUARANTINED: "quarantined",
  REVERTED: "reverted",
};

const INTEGRITY_VARIANT: Record<IntegrityState, BadgeProps["variant"]> = {
  VALID: "active",
  NEEDS_RECHECK: "recheck",
  INVALIDATED: "reverted",
};

const DECISION_VARIANT: Record<IngestionDecision, BadgeProps["variant"]> = {
  CREATE: "active",
  UPDATE: "active",
  MODIFY: "modified",
  COEXIST: "coexist",
  REJECT: "reverted",
};

const RISK_VARIANT: Record<RiskLevel, BadgeProps["variant"]> = {
  NONE: "secondary",
  LOW: "active",
  MEDIUM: "quarantined",
  HIGH: "reverted",
};

const EVENT_VARIANT: Record<EventType, BadgeProps["variant"]> = {
  MEMORY_CREATED: "active",
  MEMORY_UPDATED: "active",
  MEMORY_MODIFIED: "modified",
  BRANCH_COEXISTED: "coexist",
  CLAIM_QUARANTINED: "quarantined",
  EVENT_REVERTED: "reverted",
  QUARANTINE_PROMOTED: "active",
  QUARANTINE_DISMISSED: "superseded",
  DEPENDENCY_FLAGGED: "quarantined",
};

export function MemoryStatusBadge({ status }: { status: MemoryStatus }) {
  return (
    <Badge variant={MEMORY_STATUS_VARIANT[status]} className="font-mono">
      {status}
    </Badge>
  );
}

export function IntegrityBadge({ state }: { state: IntegrityState }) {
  return (
    <Badge variant={INTEGRITY_VARIANT[state]} className="font-mono">
      {state}
    </Badge>
  );
}

export function DecisionBadge({ decision }: { decision: IngestionDecision }) {
  return (
    <Badge variant={DECISION_VARIANT[decision]} className="font-mono">
      {decision}
    </Badge>
  );
}

export function RiskBadge({ risk }: { risk: RiskLevel }) {
  return (
    <Badge variant={RISK_VARIANT[risk]} className="font-mono">
      RISK: {risk}
    </Badge>
  );
}

export function EventTypeBadge({ eventType }: { eventType: EventType }) {
  return (
    <Badge variant={EVENT_VARIANT[eventType]} className="font-mono">
      {eventType}
    </Badge>
  );
}

