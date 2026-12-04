import type { Dispatch, ReactNode, SetStateAction } from "react";
import { Plus, Trash2 } from "lucide-react";

import type {
  CriticalityLevel,
  EvidenceType,
  RelationType,
  ScopeMode,
} from "@/api/types";
import { StateBanner } from "@/components/shared/StateBanner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import {
  makeRowId,
  REGISTERED_SOURCE_EXAMPLES,
  type EditorFormState,
} from "@/lib/claimForm";

interface StructuredClaimEditorProps {
  form: EditorFormState;
  setForm: Dispatch<SetStateAction<EditorFormState>>;
  validationErrors: string[];
  idPrefix?: string;
  footer?: ReactNode;
}

export function StructuredClaimEditor({
  form,
  setForm,
  validationErrors,
  idPrefix = "claim",
  footer,
}: StructuredClaimEditorProps) {
  return (
    <div className="space-y-6">
      {/* Core Claim Triple */}
      <div className="space-y-3">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
          Claim Definition
        </h3>
        <div className="grid gap-3 md:grid-cols-3">
          <div className="space-y-1.5">
            <label
              htmlFor={`${idPrefix}-subject`}
              className="text-xs font-medium text-foreground"
            >
              Subject *
            </label>
            <Input
              id={`${idPrefix}-subject`}
              value={form.subject}
              onChange={(e) =>
                setForm((p) => ({ ...p, subject: e.target.value }))
              }
              placeholder="e.g. AuthService"
            />
          </div>
          <div className="space-y-1.5">
            <label
              htmlFor={`${idPrefix}-predicate`}
              className="text-xs font-medium text-foreground"
            >
              Predicate *
            </label>
            <Input
              id={`${idPrefix}-predicate`}
              value={form.predicate}
              onChange={(e) =>
                setForm((p) => ({ ...p, predicate: e.target.value }))
              }
              placeholder="e.g. auth_mode"
            />
          </div>
          <div className="space-y-1.5">
            <label
              htmlFor={`${idPrefix}-object`}
              className="text-xs font-medium text-foreground"
            >
              Object Value *
            </label>
            <Input
              id={`${idPrefix}-object`}
              value={form.object_value}
              onChange={(e) =>
                setForm((p) => ({ ...p, object_value: e.target.value }))
              }
              placeholder="e.g. opaque"
            />
          </div>
        </div>

        <div className="space-y-1.5">
          <label
            htmlFor={`${idPrefix}-raw-statement`}
            className="text-xs font-medium text-foreground"
          >
            Raw Statement *
          </label>
          <Input
            id={`${idPrefix}-raw-statement`}
            value={form.raw_statement}
            onChange={(e) =>
              setForm((p) => ({ ...p, raw_statement: e.target.value }))
            }
            placeholder="Human-readable canonical statement for this claim"
          />
        </div>

        <div className="grid gap-3 md:grid-cols-4">
          <div className="space-y-1.5">
            <label
              htmlFor={`${idPrefix}-scope-mode`}
              className="text-xs font-medium text-foreground"
            >
              Context Scope Mode
            </label>
            <Select
              id={`${idPrefix}-scope-mode`}
              value={form.scope_mode}
              onChange={(e) =>
                setForm((p) => ({
                  ...p,
                  scope_mode: e.target.value as ScopeMode,
                }))
              }
            >
              <option value="UNSPECIFIED">UNSPECIFIED (unknown scope)</option>
              <option value="EXPLICIT">EXPLICIT (declared context)</option>
              <option value="GLOBAL_WILDCARD">
                GLOBAL_WILDCARD (explicitly global)
              </option>
            </Select>
          </div>
          <div className="space-y-1.5">
            <label
              htmlFor={`${idPrefix}-criticality`}
              className="text-xs font-medium text-foreground"
            >
              Criticality
            </label>
            <Select
              id={`${idPrefix}-criticality`}
              value={form.criticality}
              onChange={(e) =>
                setForm((p) => ({
                  ...p,
                  criticality: e.target.value as CriticalityLevel,
                }))
              }
            >
              <option value="NORMAL">NORMAL</option>
              <option value="HIGH">HIGH</option>
            </Select>
          </div>
          <div className="space-y-1.5">
            <label
              htmlFor={`${idPrefix}-valid-from`}
              className="text-xs font-medium text-muted-foreground"
            >
              Valid From (optional UTC ISO)
            </label>
            <Input
              id={`${idPrefix}-valid-from`}
              value={form.valid_from}
              onChange={(e) =>
                setForm((p) => ({ ...p, valid_from: e.target.value }))
              }
              placeholder="2026-11-28T00:00:00Z"
              className="font-mono"
            />
          </div>
          <div className="space-y-1.5">
            <label
              htmlFor={`${idPrefix}-valid-to`}
              className="text-xs font-medium text-muted-foreground"
            >
              Valid To (optional UTC ISO)
            </label>
            <Input
              id={`${idPrefix}-valid-to`}
              value={form.valid_to}
              onChange={(e) =>
                setForm((p) => ({ ...p, valid_to: e.target.value }))
              }
              placeholder="Leave blank if unbounded"
              className="font-mono"
            />
          </div>
        </div>

        <p className="text-[11px] text-muted-foreground">
          {form.scope_mode === "UNSPECIFIED" &&
            "UNSPECIFIED context is treated as ambiguous/unknown scope (not global truth) during triage and impact checks."}
          {form.scope_mode === "EXPLICIT" &&
            "EXPLICIT compares declared context dimensions for DISJOINT vs OVERLAPPING truth branches."}
          {form.scope_mode === "GLOBAL_WILDCARD" &&
            "GLOBAL_WILDCARD explicitly asserts this claim across all context scopes."}
        </p>
      </div>

      {/* Context Dimensions Builder */}
      <div className="space-y-2.5 border-t border-border pt-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
              Context Dimensions (Optional Key → Values)
            </h3>
            <p className="text-[11px] text-muted-foreground">
              Comma-separate values per dimension (e.g.{" "}
              <code className="font-mono">env</code> →{" "}
              <code className="font-mono">prod</code>).
            </p>
          </div>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() =>
              setForm((p) => ({
                ...p,
                scope_mode:
                  p.scope_mode === "UNSPECIFIED" ? "EXPLICIT" : p.scope_mode,
                contextRows: [
                  ...p.contextRows,
                  { id: makeRowId(), key: "", valuesText: "" },
                ],
              }))
            }
          >
            <Plus className="h-3.5 w-3.5" />
            Add Context Dimension
          </Button>
        </div>

        {form.contextRows.length > 0 && (
          <div className="space-y-2">
            {form.contextRows.map((row) => (
              <div key={row.id} className="grid gap-2 sm:grid-cols-12">
                <Input
                  className="sm:col-span-4 font-mono"
                  placeholder="Dimension key (e.g. env)"
                  aria-label="Context key"
                  value={row.key}
                  onChange={(e) =>
                    setForm((p) => ({
                      ...p,
                      contextRows: p.contextRows.map((item) =>
                        item.id === row.id
                          ? { ...item, key: e.target.value }
                          : item,
                      ),
                    }))
                  }
                />
                <Input
                  className="sm:col-span-7 font-mono"
                  placeholder="Comma-separated values (e.g. prod, staging)"
                  aria-label="Context values"
                  value={row.valuesText}
                  onChange={(e) =>
                    setForm((p) => ({
                      ...p,
                      contextRows: p.contextRows.map((item) =>
                        item.id === row.id
                          ? { ...item, valuesText: e.target.value }
                          : item,
                      ),
                    }))
                  }
                />
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  aria-label="Remove context dimension"
                  onClick={() =>
                    setForm((p) => ({
                      ...p,
                      contextRows: p.contextRows.filter(
                        (item) => item.id !== row.id,
                      ),
                    }))
                  }
                >
                  <Trash2 className="h-4 w-4 text-muted-foreground" />
                </Button>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Explicit Dependencies */}
      <div className="space-y-2.5 border-t border-border pt-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
              Declared Dependencies (Optional)
            </h3>
            <p className="text-[11px] text-muted-foreground">
              Explicit upstream references declared by this claim (
              <code className="font-mono">dependent → dependency</code>).
            </p>
          </div>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() =>
              setForm((p) => ({
                ...p,
                dependsOnRows: [
                  ...p.dependsOnRows,
                  {
                    id: makeRowId(),
                    subject: "",
                    predicate: "",
                    relation_type: "DEPENDS_ON",
                  },
                ],
              }))
            }
          >
            <Plus className="h-3.5 w-3.5" />
            Add Dependency
          </Button>
        </div>

        {form.dependsOnRows.length > 0 && (
          <div className="space-y-2">
            {form.dependsOnRows.map((dep) => (
              <div key={dep.id} className="grid gap-2 sm:grid-cols-12">
                <Input
                  className="sm:col-span-4"
                  placeholder="Upstream subject"
                  aria-label="Dependency subject"
                  value={dep.subject}
                  onChange={(e) =>
                    setForm((p) => ({
                      ...p,
                      dependsOnRows: p.dependsOnRows.map((item) =>
                        item.id === dep.id
                          ? { ...item, subject: e.target.value }
                          : item,
                      ),
                    }))
                  }
                />
                <Input
                  className="sm:col-span-4"
                  placeholder="Upstream predicate"
                  aria-label="Dependency predicate"
                  value={dep.predicate}
                  onChange={(e) =>
                    setForm((p) => ({
                      ...p,
                      dependsOnRows: p.dependsOnRows.map((item) =>
                        item.id === dep.id
                          ? { ...item, predicate: e.target.value }
                          : item,
                      ),
                    }))
                  }
                />
                <Select
                  className="sm:col-span-3"
                  aria-label="Relation type"
                  value={dep.relation_type}
                  onChange={(e) =>
                    setForm((p) => ({
                      ...p,
                      dependsOnRows: p.dependsOnRows.map((item) =>
                        item.id === dep.id
                          ? {
                              ...item,
                              relation_type: e.target.value as RelationType,
                            }
                          : item,
                      ),
                    }))
                  }
                >
                  <option value="DEPENDS_ON">DEPENDS_ON</option>
                  <option value="DERIVED_FROM">DERIVED_FROM</option>
                  <option value="VALIDATES">VALIDATES</option>
                </Select>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  aria-label="Remove dependency"
                  onClick={() =>
                    setForm((p) => ({
                      ...p,
                      dependsOnRows: p.dependsOnRows.filter(
                        (item) => item.id !== dep.id,
                      ),
                    }))
                  }
                >
                  <Trash2 className="h-4 w-4 text-muted-foreground" />
                </Button>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Evidence Provenance */}
      <div className="space-y-3 border-t border-border pt-4">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
          Evidence Provenance &amp; Observation Time
        </h3>
        <div className="grid gap-3 md:grid-cols-3">
          <div className="space-y-1.5">
            <label
              htmlFor={`${idPrefix}-evidence-source-name`}
              className="text-xs font-medium text-foreground"
            >
              Source Name * (must be registered)
            </label>
            <Input
              id={`${idPrefix}-evidence-source-name`}
              list={`${idPrefix}-registered-source-suggestions`}
              value={form.source_name}
              onChange={(e) =>
                setForm((p) => ({ ...p, source_name: e.target.value }))
              }
              placeholder="e.g. security_audit"
            />
            <datalist id={`${idPrefix}-registered-source-suggestions`}>
              {REGISTERED_SOURCE_EXAMPLES.map((src) => (
                <option key={src} value={src} />
              ))}
            </datalist>
          </div>
          <div className="space-y-1.5">
            <label
              htmlFor={`${idPrefix}-evidence-type`}
              className="text-xs font-medium text-foreground"
            >
              Evidence Type
            </label>
            <Select
              id={`${idPrefix}-evidence-type`}
              value={form.evidence_type}
              onChange={(e) =>
                setForm((p) => ({
                  ...p,
                  evidence_type: e.target.value as EvidenceType,
                }))
              }
            >
              <option value="SIGNED_SPEC">SIGNED_SPEC</option>
              <option value="DIRECT_LOG">DIRECT_LOG</option>
              <option value="DIRECT_ASSERTION">DIRECT_ASSERTION</option>
              <option value="HEARSAY_RUMOR">HEARSAY_RUMOR</option>
            </Select>
          </div>
          <div className="space-y-1.5">
            <label
              htmlFor={`${idPrefix}-evidence-origin-ref`}
              className="text-xs font-medium text-foreground"
            >
              Origin Ref *
            </label>
            <Input
              id={`${idPrefix}-evidence-origin-ref`}
              value={form.origin_ref}
              onChange={(e) =>
                setForm((p) => ({ ...p, origin_ref: e.target.value }))
              }
              placeholder="e.g. audit-119"
            />
          </div>
        </div>

        <div className="grid gap-3 md:grid-cols-3">
          <div className="space-y-1.5">
            <label
              htmlFor={`${idPrefix}-evidence-author-id`}
              className="text-xs font-medium text-muted-foreground"
            >
              Author ID (optional)
            </label>
            <Input
              id={`${idPrefix}-evidence-author-id`}
              value={form.author_id}
              onChange={(e) =>
                setForm((p) => ({ ...p, author_id: e.target.value }))
              }
              placeholder="Optional author identifier"
            />
          </div>
          <div className="space-y-1.5">
            <label
              htmlFor={`${idPrefix}-evidence-correlation-group`}
              className="text-xs font-medium text-muted-foreground"
            >
              Correlation Group ID (optional)
            </label>
            <Input
              id={`${idPrefix}-evidence-correlation-group`}
              value={form.correlation_group_id}
              onChange={(e) =>
                setForm((p) => ({
                  ...p,
                  correlation_group_id: e.target.value,
                }))
              }
              placeholder="Optional correlation group"
            />
          </div>
          <div className="space-y-1.5">
            <label
              htmlFor={`${idPrefix}-observed-at`}
              className="text-xs font-medium text-muted-foreground"
            >
              Observed At (optional UTC ISO)
            </label>
            <Input
              id={`${idPrefix}-observed-at`}
              value={form.observed_at}
              onChange={(e) =>
                setForm((p) => ({ ...p, observed_at: e.target.value }))
              }
              placeholder="Leave blank for server UTC now"
              className="font-mono"
            />
          </div>
        </div>

        <div className="space-y-1.5">
          <label
            htmlFor={`${idPrefix}-evidence-raw-text`}
            className="text-xs font-medium text-foreground"
          >
            Supporting Evidence Excerpt (raw_text) *
          </label>
          <Textarea
            id={`${idPrefix}-evidence-raw-text`}
            value={form.evidence_raw_text}
            onChange={(e) =>
              setForm((p) => ({ ...p, evidence_raw_text: e.target.value }))
            }
            placeholder="Verbatim evidence text recorded in provenance ledger…"
            rows={3}
          />
        </div>
      </div>

      {validationErrors.length > 0 && (
        <StateBanner
          tone="warning"
          title="Fix validation errors before continuing"
          description={validationErrors.join(" • ")}
        />
      )}

      {footer}
    </div>
  );
}

