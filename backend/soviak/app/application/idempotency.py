from __future__ import annotations

from dataclasses import dataclass
from threading import Lock
from typing import Protocol
from uuid import UUID

from ..domain.decision import DecisionExplanation


@dataclass(frozen=True)
class StoredDecision:
    fingerprint: str
    decision: DecisionExplanation


class IdempotencyStore(Protocol):
    def get(self, action_id: UUID) -> StoredDecision | None: ...

    def save(self, action_id: UUID, value: StoredDecision) -> None: ...


class InMemoryIdempotencyStore:
    """Process-local store; replace with PostgreSQL for multi-instance safety."""

    def __init__(self) -> None:
        self._items: dict[UUID, StoredDecision] = {}
        self._lock = Lock()

    def get(self, action_id: UUID) -> StoredDecision | None:
        with self._lock:
            return self._items.get(action_id)

    def save(self, action_id: UUID, value: StoredDecision) -> None:
        with self._lock:
            self._items.setdefault(action_id, value)

