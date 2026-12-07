"""Evaluation harness for MemoraX deterministic conflict resolution.

Runs every labeled benchmark case against a fresh in-memory repository,
computes overall accuracy, per-decision precision & recall, and a confusion matrix,
and writes EVAL_RESULTS.md at the repository root.
"""

from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path
import sys
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.api.dependencies import default_sources
from app.models.schemas import IngestClaimRequest, IngestionDecision
from app.repositories import InMemoryMemoryRepository
from app.services.triage_kernel import TriageKernel


DECISION_ORDER = [
    IngestionDecision.CREATE.value,
    IngestionDecision.UPDATE.value,
    IngestionDecision.MODIFY.value,
    IngestionDecision.COEXIST.value,
    IngestionDecision.REJECT.value,
]

DEFAULT_CASES_PATH = ROOT_DIR / "eval" / "conflict_cases.json"
DEFAULT_RESULTS_MD_PATH = ROOT_DIR / "EVAL_RESULTS.md"


def evaluate_conflict_cases(
    cases_path: Path = DEFAULT_CASES_PATH,
    write_markdown_path: Path | None = DEFAULT_RESULTS_MD_PATH,
) -> dict[str, Any]:
    """Run all conflict benchmark cases and return structured accuracy, metrics, and confusion matrix."""
    cases = json.loads(cases_path.read_text(encoding="utf-8"))
    total = len(cases)
    correct = 0
    failures: list[dict[str, Any]] = []
    confusion: dict[str, dict[str, int]] = {
        exp: {pred: 0 for pred in DECISION_ORDER} for exp in DECISION_ORDER
    }
    category_stats: dict[str, dict[str, int]] = defaultdict(lambda: {"total": 0, "passed": 0})

    for case in cases:
        repo = InMemoryMemoryRepository(initial_sources=default_sources())
        kernel = TriageKernel(repo)

        for setup in case.get("setup_claims", []):
            setup_req = IngestClaimRequest.model_validate(
                {**setup, "dry_run": False, "confirm_high_impact": True}
            )
            kernel.ingest(setup_req)

        incoming_raw = dict(case["incoming_claim"])
        incoming_raw.setdefault("dry_run", False)
        incoming_raw.setdefault("confirm_high_impact", True)
        incoming_req = IngestClaimRequest.model_validate(incoming_raw)
        resp = kernel.ingest(incoming_req)

        exp_dec = case["expected_decision"]
        exp_status = case["expected_status"]
        pred_dec = resp.decision.value
        pred_status = resp.resulting_status.value

        confusion[exp_dec][pred_dec] += 1
        category_stats[case["category"]]["total"] += 1

        ok = (pred_dec == exp_dec) and (pred_status == exp_status)
        if ok and "expected_modify_subtype" in case:
            ok = resp.explanation.modify_subtype == case["expected_modify_subtype"]
        if ok and "expected_correlated" in case:
            ok = resp.explanation.correlated_duplicate_detected == case["expected_correlated"]

        if ok:
            correct += 1
            category_stats[case["category"]]["passed"] += 1
        else:
            failures.append(
                {
                    "id": case["id"],
                    "category": case["category"],
                    "expected": f"{exp_dec}/{exp_status}",
                    "predicted": f"{pred_dec}/{pred_status}",
                    "modify_subtype": resp.explanation.modify_subtype,
                    "correlated": resp.explanation.correlated_duplicate_detected,
                    "reason": resp.explanation.rejection_reason or resp.explanation.bitemporal_action,
                }
            )

    accuracy = (correct / total) if total else 0.0

    per_decision: dict[str, dict[str, float | int]] = {}
    for dec in DECISION_ORDER:
        tp = confusion[dec][dec]
        fp = sum(confusion[other][dec] for other in DECISION_ORDER if other != dec)
        fn = sum(confusion[dec][other] for other in DECISION_ORDER if other != dec)
        precision = tp / (tp + fp) if (tp + fp) > 0 else 1.0
        recall = tp / (tp + fn) if (tp + fn) > 0 else 1.0
        per_decision[dec] = {
            "support": tp + fn,
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "precision": round(precision, 4),
            "recall": round(recall, 4),
        }

    report = {
        "total": total,
        "correct": correct,
        "accuracy": round(accuracy, 4),
        "per_decision": per_decision,
        "confusion": confusion,
        "category_stats": dict(category_stats),
        "failures": failures,
    }

    if write_markdown_path is not None:
        write_markdown_path.write_text(render_eval_markdown(report), encoding="utf-8")

    return report


def render_eval_markdown(report: dict[str, Any]) -> str:
    """Format evaluation metrics and confusion matrix into EVAL_RESULTS.md."""
    lines = [
        "# MemoraX Deterministic Conflict Evaluation Results",
        "",
        f"- **Dataset:** `eval/conflict_cases.json` ({report['total']} labeled multi-step conflict cases)",
        f"- **Overall Accuracy:** **{report['accuracy'] * 100:.1f}%** ({report['correct']} / {report['total']})",
        "- **Runtime:** Offline deterministic `InMemoryMemoryRepository` + `TriageKernel` (zero external LLM calls)",
        "",
        "## Per-Decision Precision & Recall",
        "",
        "| Decision | Support | Precision | Recall |",
        "| --- | ---: | ---: | ---: |",
    ]
    for dec in DECISION_ORDER:
        m = report["per_decision"][dec]
        lines.append(
            f"| `{dec}` | {m['support']} | {m['precision'] * 100:.1f}% | {m['recall'] * 100:.1f}% |"
        )

    lines.extend(
        [
            "",
            "## Category Breakdown",
            "",
            "| Category | Passed | Total | Accuracy |",
            "| --- | ---: | ---: | ---: |",
        ]
    )
    for cat, stats in sorted(report["category_stats"].items()):
        acc = (stats["passed"] / stats["total"] * 100) if stats["total"] else 0.0
        lines.append(f"| `{cat}` | {stats['passed']} | {stats['total']} | {acc:.1f}% |")

    lines.extend(
        [
            "",
            "## Confusion Matrix (Rows = Expected, Columns = Predicted)",
            "",
            "| Expected \\ Predicted | " + " | ".join(DECISION_ORDER) + " |",
            "| --- | " + " | ".join("---:" for _ in DECISION_ORDER) + " |",
        ]
    )
    for exp in DECISION_ORDER:
        row_counts = " | ".join(str(report["confusion"][exp][pred]) for pred in DECISION_ORDER)
        lines.append(f"| `{exp}` | {row_counts} |")

    if report["failures"]:
        lines.extend(["", "## Failures", ""])
        for f in report["failures"]:
            lines.append(
                f"- `{f['id']}` ({f['category']}): expected `{f['expected']}`, got `{f['predicted']}` ({f['reason']})"
            )
    else:
        lines.extend(["", "## Failures", "", "None — all cases matched expected decision, status, and metadata."])

    lines.append("")
    return "\n".join(lines)


def main() -> None:
    report = evaluate_conflict_cases()
    print(
        f"Evaluated {report['total']} cases: "
        f"{report['correct']}/{report['total']} passed "
        f"(accuracy={report['accuracy'] * 100:.1f}%)"
    )
    for dec in DECISION_ORDER:
        m = report["per_decision"][dec]
        print(
            f"  {dec:8s}: support={m['support']:2d}  "
            f"precision={m['precision'] * 100:5.1f}%  recall={m['recall'] * 100:5.1f}%"
        )


if __name__ == "__main__":
    main()
