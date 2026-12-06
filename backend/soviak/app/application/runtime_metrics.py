from __future__ import annotations

from decimal import Decimal
from threading import Lock

from ..domain.contracts import DecisionOutcome


class RuntimeMetrics:
    def __init__(self) -> None:
        self._lock = Lock()
        self.workflows_started = 0
        self.workflows_completed = 0
        self.actions_blocked = 0
        self.recoveries_successful = 0
        self.alternatives_rejected = 0
        self.total_cost = Decimal("0")
        self._evaluation_latencies: list[float] = []

    def workflow_started(self) -> None:
        with self._lock:
            self.workflows_started += 1

    def workflow_completed(self) -> None:
        with self._lock:
            self.workflows_completed += 1

    def action_evaluated(self, outcome: DecisionOutcome, evaluation_ms: float) -> None:
        with self._lock:
            self._evaluation_latencies.append(evaluation_ms)
            if outcome is DecisionOutcome.DENY:
                self.actions_blocked += 1

    def recovery_successful(self) -> None:
        with self._lock:
            self.recoveries_successful += 1

    def alternative_rejected(self) -> None:
        with self._lock:
            self.alternatives_rejected += 1

    def cost_recorded(self, amount: Decimal) -> None:
        with self._lock:
            self.total_cost += amount

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            latencies = sorted(self._evaluation_latencies)
            return {
                "workflows_started": self.workflows_started,
                "workflows_completed": self.workflows_completed,
                "actions_blocked": self.actions_blocked,
                "recoveries_successful": self.recoveries_successful,
                "alternatives_rejected": self.alternatives_rejected,
                "evaluation_count": len(latencies),
                "evaluation_latency_p50_ms": self._percentile(latencies, 0.50),
                "evaluation_latency_p95_ms": self._percentile(latencies, 0.95),
                "total_cost": str(self.total_cost),
                "cost_per_workflow": str(
                    self.total_cost / self.workflows_completed
                    if self.workflows_completed
                    else Decimal("0")
                ),
                "operational_continuity_rate": (
                    self.workflows_completed / self.workflows_started
                    if self.workflows_started
                    else 0.0
                ),
            }

    @staticmethod
    def _percentile(values: list[float], rank: float) -> float:
        if not values:
            return 0.0
        return values[min(len(values) - 1, int((len(values) - 1) * rank))]

