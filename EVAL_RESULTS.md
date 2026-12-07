# MemoraX Deterministic Conflict Evaluation Results

- **Dataset:** `eval/conflict_cases.json` (32 labeled multi-step conflict cases)
- **Overall Accuracy:** **100.0%** (32 / 32)
- **Runtime:** Offline deterministic `InMemoryMemoryRepository` + `TriageKernel` (zero external LLM calls)

## Per-Decision Precision & Recall

| Decision | Support | Precision | Recall |
| --- | ---: | ---: | ---: |
| `CREATE` | 3 | 100.0% | 100.0% |
| `UPDATE` | 7 | 100.0% | 100.0% |
| `MODIFY` | 7 | 100.0% | 100.0% |
| `COEXIST` | 5 | 100.0% | 100.0% |
| `REJECT` | 10 | 100.0% | 100.0% |

## Category Breakdown

| Category | Passed | Total | Accuracy |
| --- | ---: | ---: | ---: |
| `alias_replace` | 2 | 2 | 100.0% |
| `alias_variants` | 2 | 2 | 100.0% |
| `coexist` | 5 | 5 | 100.0% |
| `correlated_rumor` | 2 | 2 | 100.0% |
| `create` | 3 | 3 | 100.0% |
| `modify_additive` | 3 | 3 | 100.0% |
| `modify_refinement` | 3 | 3 | 100.0% |
| `reject_ambiguous_context` | 2 | 2 | 100.0% |
| `reject_low_trust` | 6 | 6 | 100.0% |
| `replace` | 2 | 2 | 100.0% |
| `retroactive` | 2 | 2 | 100.0% |

## Confusion Matrix (Rows = Expected, Columns = Predicted)

| Expected \ Predicted | CREATE | UPDATE | MODIFY | COEXIST | REJECT |
| --- | ---: | ---: | ---: | ---: | ---: |
| `CREATE` | 3 | 0 | 0 | 0 | 0 |
| `UPDATE` | 0 | 7 | 0 | 0 | 0 |
| `MODIFY` | 0 | 0 | 7 | 0 | 0 |
| `COEXIST` | 0 | 0 | 0 | 5 | 0 |
| `REJECT` | 0 | 0 | 0 | 0 | 10 |

## Failures

None — all cases matched expected decision, status, and metadata.
