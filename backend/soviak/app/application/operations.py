from __future__ import annotations

from typing import Any

from ..domain.connect import ConnectionDefinition, Connector, EvidenceBundle
from ..domain.operational import Incident, InvestigationReport


class DeterministicInvestigator:
    """Builds bounded hypotheses from evidence; it does not execute fixes."""

    def investigate(
        self,
        incident: Incident,
        external_evidence: tuple[EvidenceBundle, ...] = (),
    ) -> InvestigationReport:
        evidence = incident.evidence + tuple(
            item for bundle in external_evidence for item in bundle.items
        )
        services = tuple(
            sorted({str(item["service"]) for item in evidence if item.get("service") is not None})
        )
        return InvestigationReport(
            incident_id=incident.incident_id,
            organization_id=incident.organization_id,
            hypotheses=("incident fingerprint has recurring evidence",),
            evidence=evidence,
            confidence=0.5 if evidence else 0.0,
            affected_services=services,
            proposed_correction=(
                "collect authorized repository and deployment evidence before proposing a change"
            ),
            risks=("evidence is synthetic or incomplete",),
        )


class ConnectService:
    def __init__(self, connectors: dict[str, Connector]) -> None:
        self.connectors = connectors

    def collect(self, connection: ConnectionDefinition, query: str) -> EvidenceBundle:
        connector = self.connectors.get(connection.connection_id)
        if connector is None:
            raise KeyError("connector not registered")
        result = connector.collect(connection, query)
        return EvidenceBundle(
            organization_id=connection.organization_id,
            source=connection.connection_id,
            items=(result,),
        )


class ReviewOnlyResolver:
    """Creates a proposal. Applying changes is intentionally out of scope."""

    def propose(self, investigation: InvestigationReport) -> dict[str, Any]:
        return {
            "status": "REVIEW_REQUIRED",
            "incident_id": str(investigation.incident_id),
            "organization_id": investigation.organization_id,
            "proposal": investigation.proposed_correction,
            "applied": False,
        }
