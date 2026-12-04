import type {
  ContextMap,
  CriticalityLevel,
  DependencyRef,
  EvidenceType,
  IngestClaimRequest,
  RelationType,
  ScopeMode,
} from "@/api/types";

export interface ContextRow {
  id: string;
  key: string;
  valuesText: string;
}

export interface DependencyRow {
  id: string;
  subject: string;
  predicate: string;
  relation_type: RelationType;
}

export interface EditorFormState {
  subject: string;
  predicate: string;
  object_value: string;
  raw_statement: string;
  scope_mode: ScopeMode;
  contextRows: ContextRow[];
  valid_from: string;
  valid_to: string;
  criticality: CriticalityLevel;
  dependsOnRows: DependencyRow[];
  source_name: string;
  evidence_type: EvidenceType;
  origin_ref: string;
  evidence_raw_text: string;
  author_id: string;
  correlation_group_id: string;
  observed_at: string;
  confirm_high_impact: boolean;
}

export const INITIAL_EDITOR_STATE: EditorFormState = {
  subject: "",
  predicate: "",
  object_value: "",
  raw_statement: "",
  scope_mode: "UNSPECIFIED",
  contextRows: [],
  valid_from: "",
  valid_to: "",
  criticality: "NORMAL",
  dependsOnRows: [],
  source_name: "",
  evidence_type: "DIRECT_ASSERTION",
  origin_ref: "",
  evidence_raw_text: "",
  author_id: "",
  correlation_group_id: "",
  observed_at: "",
  confirm_high_impact: false,
};

export const REGISTERED_SOURCE_EXAMPLES = [
  "official_rfc",
  "security_audit",
  "telemetry_log",
  "senior_engineer",
  "oncall_alert",
  "chat_slack",
];

const ISO_TZ_REGEX = /(Z|[+-]\d{2}:\d{2})$/i;

export function makeRowId(): string {
  return Math.random().toString(36).slice(2, 10);
}

export function isValidUtcIsoTimestamp(raw: string): boolean {
  const trimmed = raw.trim();
  if (!ISO_TZ_REGEX.test(trimmed)) {
    return false;
  }
  const parsed = Date.parse(trimmed);
  return !Number.isNaN(parsed);
}

export function contextMapToRows(
  map: ContextMap | null | undefined,
): ContextRow[] {
  if (!map) {
    return [];
  }
  return Object.entries(map).map(([key, values]) => ({
    id: makeRowId(),
    key,
    valuesText: values.join(", "),
  }));
}

export function rowsToContextMap(rows: ContextRow[]): ContextMap {
  const map: ContextMap = {};
  for (const row of rows) {
    const key = row.key.trim();
    if (!key) {
      continue;
    }
    const vals = row.valuesText
      .split(",")
      .map((item) => item.trim())
      .filter((item) => item.length > 0);
    if (vals.length > 0) {
      map[key] = vals;
    }
  }
  return map;
}

export function validateAndBuildIngestRequest(
  form: EditorFormState,
  dryRun: boolean,
): { payload: IngestClaimRequest | null; errors: string[] } {
  const errors: string[] = [];

  if (!form.subject.trim()) {
    errors.push("Subject is required.");
  }
  if (!form.predicate.trim()) {
    errors.push("Predicate is required.");
  }
  if (!form.object_value.trim()) {
    errors.push("Object value is required.");
  }
  if (!form.raw_statement.trim()) {
    errors.push("Raw statement is required.");
  }
  if (!form.source_name.trim()) {
    errors.push("Evidence source_name is required.");
  }
  if (!form.origin_ref.trim()) {
    errors.push("Evidence origin_ref is required.");
  }
  if (!form.evidence_raw_text.trim()) {
    errors.push("Evidence raw_text is required.");
  }

  if (form.valid_from.trim() && !isValidUtcIsoTimestamp(form.valid_from)) {
    errors.push(
      "valid_from must include an explicit timezone offset or 'Z' (e.g. 2026-11-15T09:00:00Z).",
    );
  }
  if (form.valid_to.trim() && !isValidUtcIsoTimestamp(form.valid_to)) {
    errors.push(
      "valid_to must include an explicit timezone offset or 'Z' (e.g. 2026-12-01T09:00:00Z).",
    );
  }
  if (
    form.valid_from.trim() &&
    form.valid_to.trim() &&
    isValidUtcIsoTimestamp(form.valid_from) &&
    isValidUtcIsoTimestamp(form.valid_to) &&
    Date.parse(form.valid_from) >= Date.parse(form.valid_to)
  ) {
    errors.push("valid_from must be strictly earlier than valid_to.");
  }
  if (form.observed_at.trim() && !isValidUtcIsoTimestamp(form.observed_at)) {
    errors.push(
      "observed_at must include an explicit timezone offset or 'Z'.",
    );
  }

  for (const row of form.contextRows) {
    const hasKey = row.key.trim().length > 0;
    const hasVals = row.valuesText.trim().length > 0;
    if ((hasKey && !hasVals) || (!hasKey && hasVals)) {
      errors.push(
        "Every context row must specify both a dimension key and at least one comma-separated value.",
      );
      break;
    }
  }

  const builtDeps: DependencyRef[] = [];
  for (const dep of form.dependsOnRows) {
    const s = dep.subject.trim();
    const p = dep.predicate.trim();
    if (!s || !p) {
      errors.push(
        "Every declared dependency must specify both subject and predicate.",
      );
      break;
    }
    builtDeps.push({
      subject: s,
      predicate: p,
      relation_type: dep.relation_type,
    });
  }

  const contextMap = rowsToContextMap(form.contextRows);
  if (form.scope_mode === "EXPLICIT" && Object.keys(contextMap).length === 0) {
    errors.push(
      "Scope mode EXPLICIT requires at least one context dimension, or select UNSPECIFIED / GLOBAL_WILDCARD.",
    );
  }

  if (errors.length > 0) {
    return { payload: null, errors };
  }

  return {
    errors: [],
    payload: {
      claim: {
        subject: form.subject.trim(),
        predicate: form.predicate.trim(),
        object_value: form.object_value.trim(),
        raw_statement: form.raw_statement.trim(),
        context: contextMap,
        scope_mode: form.scope_mode,
        valid_from: form.valid_from.trim() || null,
        valid_to: form.valid_to.trim() || null,
        criticality: form.criticality,
        depends_on: builtDeps,
      },
      evidence: {
        source_name: form.source_name.trim(),
        author_id: form.author_id.trim() || null,
        origin_ref: form.origin_ref.trim(),
        correlation_group_id: form.correlation_group_id.trim() || null,
        evidence_type: form.evidence_type,
        raw_text: form.evidence_raw_text.trim(),
      },
      observed_at: form.observed_at.trim() || null,
      dry_run: dryRun,
      confirm_high_impact: form.confirm_high_impact,
    },
  };
}

