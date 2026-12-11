"""Agent evaluation suite test verifying 22 structured scenarios and generating report."""

from pathlib import Path

from sqlalchemy.orm import Session

from app.evaluation.runner import run_evaluation_suite


def test_agent_evaluation_suite_all_scenarios_pass(db_session: Session) -> None:
    docs_dir = Path(__file__).resolve().parents[2] / "docs"
    report_path = docs_dir / "EVALUATION_REPORT.md"
    report = run_evaluation_suite(db_session, report_path=report_path)

    assert report.total_scenarios >= 20
    failures = [r for r in report.results if not r.passed]
    assert failures == [], f"Evaluation failures: {failures}"
    assert report.passed_count == report.total_scenarios
    assert report_path.exists()
