"""Evaluation harness for MemoraX deterministic conflict resolution.

Evaluates both core cases (eval/conflict_cases.json) and adversarial out-of-sample
cases (eval/adversarial_cases.json) separately and combined, reporting precision,
recall, confusion matrices, and writing EVAL_RESULTS.md.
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
DEFAULT_ADVERSARIAL_PATH = ROOT_DIR / "eval" / "adversarial_cases.json"
DEFAULT_RESULTS_MD_PATH = ROOT_DIR / "EVAL_RESULTS.md"


def _evaluate_case_list(cases: list[dict[str, Any]]) -> dict[str, Any]:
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
        if ok and "expected_bitemporal_action" in case:
            ok = resp.explanation.bitemporal_action == case["expected_bitemporal_action"]

        if ok:
            correct += 1
            category_stats[case["category"]]["passed"] += 1
        else:
            failures.append(
                {
                    "id": case["id"],
                    "category": case["category"],
                    "description": case.get("description", ""),
                    "expected": f"{exp_dec}/{exp_status}",
                    "predicted": f"{pred_dec}/{pred_status}",
                    "bitemporal_action": resp.explanation.bitemporal_action,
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

    return {
        "total": total,
        "correct": correct,
        "accuracy": round(accuracy, 4),
        "per_decision": per_decision,
        "confusion": confusion,
        "category_stats": dict(category_stats),
        "failures": failures,
    }


def evaluate_conflict_cases(
    cases_path: Path = DEFAULT_CASES_PATH,
    adversarial_path: Path = DEFAULT_ADVERSARIAL_PATH,
    write_markdown_path: Path | None = DEFAULT_RESULTS_MD_PATH,
) -> dict[str, Any]:
    """Run core and adversarial conflict suites separately and report combined metrics."""
    core_cases = json.loads(cases_path.read_text(encoding="utf-8"))
    adv_cases = (
        json.loads(adversarial_path.read_text(encoding="utf-8"))
        if adversarial_path.exists()
        else []
    )

    core_report = _evaluate_case_list(core_cases)
    adv_report = _evaluate_case_list(adv_cases)
    combined_report = _evaluate_case_list(core_cases + adv_cases)

    report = {
        # Top-level summary preserves backward compatibility while breaking down core vs adversarial
        "total": combined_report["total"],
        "correct": combined_report["correct"],
        "accuracy": combined_report["accuracy"],
        "per_decision": combined_report["per_decision"],
        "confusion": combined_report["confusion"],
        "category_stats": combined_report["category_stats"],
        "failures": combined_report["failures"],
        "core": core_report,
        "adversarial": adv_report,
        "combined": combined_report,
    }

    if write_markdown_path is not None:
        write_markdown_path.write_text(render_eval_markdown(report), encoding="utf-8")

    return report


def _render_suite_section(title: str, dataset_label: str, suite: dict[str, Any]) -> list[str]:
    lines = [
        f"## {title}",
        "",
        f"- **Dataset:** `{dataset_label}` ({suite['total']} cases)",
        f"- **Accuracy:** **{suite['accuracy'] * 100:.1f}%** ({suite['correct']} / {suite['total']})",
        "",
        "| Decision | Support | Precision | Recall |",
        "| --- | ---: | ---: | ---: |",
    ]
    for dec in DECISION_ORDER:
        m = suite["per_decision"][dec]
        lines.append(
            f"| `{dec}` | {m['support']} | {m['precision'] * 100:.1f}% | {m['recall'] * 100:.1f}% |"
        )

    lines.extend(
        [
            "",
            "| Category | Passed | Total | Accuracy |",
            "| --- | ---: | ---: | ---: |",
        ]
    )
    for cat, stats in sorted(suite["category_stats"].items()):
        acc = (stats["passed"] / stats["total"] * 100) if stats["total"] else 0.0
        lines.append(f"| `{cat}` | {stats['passed']} | {stats['total']} | {acc:.1f}% |")

    lines.extend(
        [
            "",
            "| Expected \\ Predicted | " + " | ".join(DECISION_ORDER) + " |",
            "| --- | " + " | ".join("---:" for _ in DECISION_ORDER) + " |",
        ]
    )
    for exp in DECISION_ORDER:
        row_counts = " | ".join(str(suite["confusion"][exp][pred]) for pred in DECISION_ORDER)
        lines.append(f"| `{exp}` | {row_counts} |")

    lines.append("")
    if suite["failures"]:
        lines.append("### Failures")
        lines.append("")
        for f in suite["failures"]:
            lines.append(
                f"- `{f['id']}` ({f['category']}): expected `{f['expected']}`, got `{f['predicted']}` (`{f['reason']}`) — {f['description']}"
            )
    else:
        lines.append("### Failures")
        lines.append("")
        lines.append("None.")
    lines.append("")
    return lines


def render_eval_markdown(report: dict[str, Any]) -> str:
    """Format Core, Adversarial, and Combined evaluation metrics into EVAL_RESULTS.md."""
    core = report["core"]
    adv = report["adversarial"]
    combined = report["combined"]

    lines = [
        "# MemoraX Deterministic Conflict Evaluation Results",
        "",
        "- **Runtime:** Offline deterministic `InMemoryMemoryRepository` + `TriageKernel` (zero external LLM calls)",
        "- **Scope:** Tests the deterministic conflict-resolution engine against hand-labeled cases; Gemini extraction is evaluated separately.",
        "",
        "## Summary",
        "",
        "| Suite | Cases | Passed | Accuracy |",
        "| --- | ---: | ---: | ---: |",
        f"| **Core cases** (`eval/conflict_cases.json`) | {core['total']} | {core['correct']} | **{core['accuracy'] * 100:.1f}%** |",
        f"| **Adversarial cases** (`eval/adversarial_cases.json`) | {adv['total']} | {adv['correct']} | **{adv['accuracy'] * 100:.1f}%** |",
        f"| **Combined total** | {combined['total']} | {combined['correct']} | **{combined['accuracy'] * 100:.1f}%** |",
        "",
    ]
    lines.extend(_render_suite_section("Core Cases", "eval/conflict_cases.json", core))
    lines.extend(_render_suite_section("Adversarial Cases", "eval/adversarial_cases.json", adv))
    lines.extend(_render_suite_section("Combined Confusion Matrix & Totals", "eval/conflict_cases.json + eval/adversarial_cases.json", combined))
    return "\n".join(lines)


def main() -> None:
    report = evaluate_conflict_cases()
    for name in ("core", "adversarial", "combined"):
        suite = report[name]
        print(
            f"[{name.upper():11s}] {suite['correct']:2d}/{suite['total']:2d} passed "
            f"(accuracy={suite['accuracy'] * 100:.1f}%)"
        )
        if suite["failures"]:
            for fail in suite["failures"]:
                print(
                    f"   FAIL {fail['id']}: expected={fail['expected']} got={fail['predicted']} ({fail['reason']})"
                )


if __name__ == "__main__":
    main()
