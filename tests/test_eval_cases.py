"""Pytest gate verifying MemoraX accuracy on core and adversarial eval suites."""

from eval.run_eval import DEFAULT_RESULTS_MD_PATH, evaluate_conflict_cases


def test_conflict_eval_benchmark_accuracy() -> None:
    report = evaluate_conflict_cases(write_markdown_path=DEFAULT_RESULTS_MD_PATH)
    assert report["core"]["total"] >= 30
    assert report["core"]["accuracy"] >= 0.90, f"Core eval failures: {report['core']['failures']}"
    assert report["adversarial"]["total"] >= 10
    assert report["adversarial"]["accuracy"] >= 0.80, (
        f"Adversarial eval failures: {report['adversarial']['failures']}"
    )
