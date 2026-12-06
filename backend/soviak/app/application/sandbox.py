from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from threading import Lock
from typing import Any

from ..infrastructure.providers import Provider


class SandboxError(RuntimeError):
    pass


class SandboxTimeout(SandboxError):
    pass


class SandboxProviderUnavailable(SandboxError):
    pass


class SandboxBudgetExceeded(SandboxError):
    pass


@dataclass(frozen=True)
class SandboxConfig:
    max_actions: int = 20
    timeout_ms: int = 2_000
    budget: Decimal = Decimal("10.00")
    cost_per_action: Decimal = Decimal("0.00")
    provider_outage: bool = False
    unexpected_response: bool = False
    simulated_delay_ms: int = 0
    synthetic_dataset: str = "procurement-v1"


@dataclass(frozen=True)
class SandboxCall:
    operation: str
    arguments: dict[str, Any]
    status: str
    cost: Decimal
    latency_ms: float


class SandboxProvider(Provider):
    """Deterministic provider: no network, filesystem, email or production data."""

    name = "sandbox-mock"

    def __init__(self, config: SandboxConfig | None = None) -> None:
        self.config = config or SandboxConfig()
        self.calls: list[SandboxCall] = []
        self._spent = Decimal("0")
        self._lock = Lock()

    def execute(self, operation: str, arguments: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            if len(self.calls) >= self.config.max_actions:
                raise SandboxError("sandbox action limit exceeded")
            if self.config.simulated_delay_ms > self.config.timeout_ms:
                raise SandboxTimeout("sandbox timeout exceeded")
            if self.config.provider_outage:
                self.calls.append(
                    SandboxCall(operation, arguments, "provider_unavailable", Decimal("0"), 0.0)
                )
                raise SandboxProviderUnavailable("sandbox provider outage simulated")
            next_spent = self._spent + self.config.cost_per_action
            if next_spent > self.config.budget:
                raise SandboxBudgetExceeded("sandbox budget exceeded")
            self._spent = next_spent
            status = "unexpected" if self.config.unexpected_response else "success"
            call = SandboxCall(
                operation,
                arguments,
                status,
                self.config.cost_per_action,
                float(self.config.simulated_delay_ms),
            )
            self.calls.append(call)
            if self.config.unexpected_response:
                return {"status": "warning", "synthetic": True, "unexpected": True}
            return {
                "status": "success",
                "synthetic": True,
                "dataset": self.config.synthetic_dataset,
                "operation": operation,
            }

    @property
    def spent(self) -> Decimal:
        return self._spent

