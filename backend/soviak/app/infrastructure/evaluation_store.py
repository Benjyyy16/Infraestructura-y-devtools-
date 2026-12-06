from __future__ import annotations

from threading import Lock
from uuid import UUID

from ..domain.evaluation import EvaluationReport, EvaluationSuite


class EvaluationNotFound(KeyError):
    pass


class InMemoryEvaluationStore:
    def __init__(self) -> None:
        self._suites: dict[tuple[str, str], EvaluationSuite] = {}
        self._reports: dict[UUID, EvaluationReport] = {}
        self._lock = Lock()

    def save_suite(self, suite: EvaluationSuite) -> EvaluationSuite:
        with self._lock:
            self._suites[(suite.organization_id, suite.suite_id)] = suite
            return suite

    def get_suite(self, organization_id: str, suite_id: str) -> EvaluationSuite:
        with self._lock:
            suite = self._suites.get((organization_id, suite_id))
            if suite is None:
                raise EvaluationNotFound("evaluation suite not found")
            return suite

    def save_report(self, report: EvaluationReport) -> EvaluationReport:
        with self._lock:
            self._reports[report.evaluation_id] = report
            return report

    def get_report(self, evaluation_id: UUID) -> EvaluationReport:
        with self._lock:
            report = self._reports.get(evaluation_id)
            if report is None:
                raise EvaluationNotFound("evaluation report not found")
            return report

    def list_reports(self, organization_id: str | None = None) -> tuple[EvaluationReport, ...]:
        with self._lock:
            values = tuple(self._reports.values())
            if organization_id is None:
                return values
            return tuple(item for item in values if item.organization_id == organization_id)

