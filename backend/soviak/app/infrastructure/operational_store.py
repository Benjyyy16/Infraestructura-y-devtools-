from __future__ import annotations

from threading import Lock

from ..domain.operational import Incident, OperationalEvent


class InMemoryOperationalStore:
    """Local MVP store with organization-scoped deduplication."""

    def __init__(self) -> None:
        self._events: dict[str, OperationalEvent] = {}
        self._incidents: dict[tuple[str, str], Incident] = {}
        self._lock = Lock()

    def ingest(self, event: OperationalEvent) -> Incident:
        key = (event.organization_id, event.fingerprint)
        with self._lock:
            self._events[str(event.event_id)] = event
            incident = self._incidents.get(key)
            if incident is None:
                incident = Incident(
                    organization_id=event.organization_id,
                    fingerprint=event.fingerprint,
                    event_ids=(event.event_id,),
                    evidence=(event.evidence,),
                )
            else:
                incident = incident.model_copy(
                    update={
                        "event_ids": incident.event_ids + (event.event_id,),
                        "evidence": incident.evidence + (event.evidence,),
                    }
                )
            self._incidents[key] = incident
            return incident

    def get(self, organization_id: str, fingerprint: str) -> Incident | None:
        with self._lock:
            return self._incidents.get((organization_id, fingerprint))
