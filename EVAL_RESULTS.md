# MemoraX Deterministic Conflict Evaluation Results

- **Runtime:** Offline deterministic `InMemoryMemoryRepository` + `TriageKernel` (zero external LLM calls)
- **Scope:** Tests the deterministic conflict-resolution engine against hand-labeled cases; Gemini extraction is evaluated separately.

## Summary

| Suite | Cases | Passed | Accuracy |
| --- | ---: | ---: | ---: |
| **Core cases** (`eval/conflict_cases.json`) | 32 | 32 | **100.0%** |
| **Adversarial cases** (`eval/adversarial_cases.json`) | 11 | 10 | **90.9%** |
| **Combined total** | 43 | 42 | **97.7%** |

## Core Cases

- **Dataset:** `eval/conflict_cases.json` (32 cases)
- **Accuracy:** **100.0%** (32 / 32)

| Decision | Support | Precision | Recall |
| --- | ---: | ---: | ---: |
| `CREATE` | 3 | 100.0% | 100.0% |
| `UPDATE` | 7 | 100.0% | 100.0% |
| `MODIFY` | 7 | 100.0% | 100.0% |
| `COEXIST` | 5 | 100.0% | 100.0% |
| `REJECT` | 10 | 100.0% | 100.0% |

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

| Expected \ Predicted | CREATE | UPDATE | MODIFY | COEXIST | REJECT |
| --- | ---: | ---: | ---: | ---: | ---: |
| `CREATE` | 3 | 0 | 0 | 0 | 0 |
| `UPDATE` | 0 | 7 | 0 | 0 | 0 |
| `MODIFY` | 0 | 0 | 7 | 0 | 0 |
| `COEXIST` | 0 | 0 | 0 | 5 | 0 |
| `REJECT` | 0 | 0 | 0 | 0 | 10 |

### Failures

None.

## Adversarial Cases

- **Dataset:** `eval/adversarial_cases.json` (11 cases)
- **Accuracy:** **90.9%** (10 / 11)

| Decision | Support | Precision | Recall |
| --- | ---: | ---: | ---: |
| `CREATE` | 2 | 100.0% | 100.0% |
| `UPDATE` | 6 | 100.0% | 83.3% |
| `MODIFY` | 0 | 100.0% | 100.0% |
| `COEXIST` | 0 | 100.0% | 100.0% |
| `REJECT` | 3 | 75.0% | 100.0% |

| Category | Passed | Total | Accuracy |
| --- | ---: | ---: | ---: |
| `alias_collision_boundary` | 1 | 1 | 100.0% |
| `already_expired_fact` | 1 | 1 | 100.0% |
| `ambiguous_vs_scoped_and_global` | 1 | 1 | 100.0% |
| `case_whitespace_no_op` | 1 | 1 | 100.0% |
| `high_impact_medium_source` | 1 | 1 | 100.0% |
| `high_trust_within_margin` | 1 | 1 | 100.0% |
| `low_trust_agreement` | 0 | 1 | 0.0% |
| `many_duplicate_no_op` | 1 | 1 | 100.0% |
| `refinement_false_positive` | 2 | 2 | 100.0% |
| `retroactive_multi_slice_overlap` | 1 | 1 | 100.0% |

| Expected \ Predicted | CREATE | UPDATE | MODIFY | COEXIST | REJECT |
| --- | ---: | ---: | ---: | ---: | ---: |
| `CREATE` | 2 | 0 | 0 | 0 | 0 |
| `UPDATE` | 0 | 5 | 0 | 0 | 1 |
| `MODIFY` | 0 | 0 | 0 | 0 | 0 |
| `COEXIST` | 0 | 0 | 0 | 0 | 0 |
| `REJECT` | 0 | 0 | 0 | 0 | 3 |

### Failures

- `A04` (low_trust_agreement): expected `UPDATE/ACTIVE`, got `REJECT/QUARANTINED` (`INSUFFICIENT_SOURCE_CONFIDENCE`) — Low-trust Slack message agreeing with a high-trust active fact is NOT a conflict and should not quarantine

## Combined Confusion Matrix & Totals

- **Dataset:** `eval/conflict_cases.json + eval/adversarial_cases.json` (43 cases)
- **Accuracy:** **97.7%** (42 / 43)

| Decision | Support | Precision | Recall |
| --- | ---: | ---: | ---: |
| `CREATE` | 5 | 100.0% | 100.0% |
| `UPDATE` | 13 | 100.0% | 92.3% |
| `MODIFY` | 7 | 100.0% | 100.0% |
| `COEXIST` | 5 | 100.0% | 100.0% |
| `REJECT` | 13 | 92.9% | 100.0% |

| Category | Passed | Total | Accuracy |
| --- | ---: | ---: | ---: |
| `alias_collision_boundary` | 1 | 1 | 100.0% |
| `alias_replace` | 2 | 2 | 100.0% |
| `alias_variants` | 2 | 2 | 100.0% |
| `already_expired_fact` | 1 | 1 | 100.0% |
| `ambiguous_vs_scoped_and_global` | 1 | 1 | 100.0% |
| `case_whitespace_no_op` | 1 | 1 | 100.0% |
| `coexist` | 5 | 5 | 100.0% |
| `correlated_rumor` | 2 | 2 | 100.0% |
| `create` | 3 | 3 | 100.0% |
| `high_impact_medium_source` | 1 | 1 | 100.0% |
| `high_trust_within_margin` | 1 | 1 | 100.0% |
| `low_trust_agreement` | 0 | 1 | 0.0% |
| `many_duplicate_no_op` | 1 | 1 | 100.0% |
| `modify_additive` | 3 | 3 | 100.0% |
| `modify_refinement` | 3 | 3 | 100.0% |
| `refinement_false_positive` | 2 | 2 | 100.0% |
| `reject_ambiguous_context` | 2 | 2 | 100.0% |
| `reject_low_trust` | 6 | 6 | 100.0% |
| `replace` | 2 | 2 | 100.0% |
| `retroactive` | 2 | 2 | 100.0% |
| `retroactive_multi_slice_overlap` | 1 | 1 | 100.0% |

| Expected \ Predicted | CREATE | UPDATE | MODIFY | COEXIST | REJECT |
| --- | ---: | ---: | ---: | ---: | ---: |
| `CREATE` | 5 | 0 | 0 | 0 | 0 |
| `UPDATE` | 0 | 12 | 0 | 0 | 1 |
| `MODIFY` | 0 | 0 | 7 | 0 | 0 |
| `COEXIST` | 0 | 0 | 0 | 5 | 0 |
| `REJECT` | 0 | 0 | 0 | 0 | 13 |

### Failures

- `A04` (low_trust_agreement): expected `UPDATE/ACTIVE`, got `REJECT/QUARANTINED` (`INSUFFICIENT_SOURCE_CONFIDENCE`) — Low-trust Slack message agreeing with a high-trust active fact is NOT a conflict and should not quarantine
