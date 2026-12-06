from __future__ import annotations

from collections.abc import Iterable

from ..domain.contracts import AuditEvent


class AuditRepository:
    """Append-only local audit sink; PostgreSQL adapter remains a later step."""

    def __init__(self) -> None:
        self._events: list[AuditEvent] = []

    def append(self, event: AuditEvent) -> None:
        self._events.append(event)

    def list(self) -> Iterable[AuditEvent]:
        return tuple(self._events)

