from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from threading import Lock
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True)
class BudgetSnapshot:
    agent_spent: Decimal
    organization_spent: Decimal


@dataclass(frozen=True)
class BudgetReservation:
    accepted: bool
    action_id: UUID
    amount: Decimal
    reason: str


class BudgetLedger(Protocol):
    def snapshot(self, agent_id: str, organization_id: str) -> BudgetSnapshot: ...

    def reserve(
        self,
        action_id: UUID,
        agent_id: str,
        organization_id: str,
        amount: Decimal,
        *,
        agent_limit: Decimal | None,
        organization_limit: Decimal | None,
    ) -> BudgetReservation: ...


class InMemoryBudgetLedger:
    """Atomic only inside this process; not a distributed guarantee."""

    def __init__(self) -> None:
        self._spent_by_agent: dict[tuple[str, str], Decimal] = {}
        self._spent_by_org: dict[str, Decimal] = {}
        self._reservations: dict[UUID, BudgetReservation] = {}
        self._reservation_inputs: dict[UUID, tuple[str, str, Decimal]] = {}
        self._lock = Lock()

    def snapshot(self, agent_id: str, organization_id: str) -> BudgetSnapshot:
        with self._lock:
            return BudgetSnapshot(
                agent_spent=self._spent_by_agent.get((organization_id, agent_id), Decimal("0")),
                organization_spent=self._spent_by_org.get(organization_id, Decimal("0")),
            )

    def reserve(
        self,
        action_id: UUID,
        agent_id: str,
        organization_id: str,
        amount: Decimal,
        *,
        agent_limit: Decimal | None,
        organization_limit: Decimal | None,
    ) -> BudgetReservation:
        with self._lock:
            existing = self._reservations.get(action_id)
            if existing is not None:
                if self._reservation_inputs[action_id] != (agent_id, organization_id, amount):
                    return BudgetReservation(False, action_id, amount, "action id conflict")
                return existing
            if (
                not agent_id
                or not organization_id
                or not isinstance(amount, Decimal)
                or not amount.is_finite()
                or amount < 0
                or any(
                    limit is not None
                    and (not limit.is_finite() or limit < 0)
                    for limit in (agent_limit, organization_limit)
                )
            ):
                return BudgetReservation(False, action_id, amount, "invalid reservation")
            agent_spent = self._spent_by_agent.get((organization_id, agent_id), Decimal("0"))
            organization_spent = self._spent_by_org.get(organization_id, Decimal("0"))
            if agent_limit is not None and agent_spent + amount > agent_limit:
                return BudgetReservation(False, action_id, amount, "agent budget exceeded")
            if organization_limit is not None and organization_spent + amount > organization_limit:
                return BudgetReservation(False, action_id, amount, "organization budget exceeded")
            reservation = BudgetReservation(True, action_id, amount, "reserved")
            self._reservations[action_id] = reservation
            self._reservation_inputs[action_id] = (agent_id, organization_id, amount)
            self._spent_by_agent[(organization_id, agent_id)] = agent_spent + amount
            self._spent_by_org[organization_id] = organization_spent + amount
            return reservation

