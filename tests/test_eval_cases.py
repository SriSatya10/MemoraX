"""Pytest gate verifying MemoraX meets >= 90% accuracy on eval/conflict_cases.json."""

from eval.run_eval import DEFAULT_RESULTS_MD_PATH, evaluate_conflict_cases


def test_conflict_eval_benchmark_accuracy() -> None:
    report = evaluate_conflict_cases(write_markdown_path=DEFAULT_RESULTS_MD_PATH)
    assert report["total"] >= 30
    assert report["accuracy"] >= 0.90, f"Eval failures: {report['failures']}"
