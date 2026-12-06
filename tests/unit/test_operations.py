from soviak.app.application.operations import (
    ConnectService,
    DeterministicInvestigator,
    ReviewOnlyResolver,
)
from soviak.app.domain.connect import (
    ConnectionDefinition,
    ConnectorKind,
    EvidenceBundle,
    MockConnector,
)
from soviak.app.domain.operational import OperationalEvent, OperationalEventType
from soviak.app.infrastructure.operational_store import InMemoryOperationalStore


def test_monitor_deduplicates_by_organization_and_fingerprint() -> None:
    store = InMemoryOperationalStore()
    first = OperationalEvent(
        organization_id="org-a",
        service="checkout",
        event_type=OperationalEventType.ERROR,
        fingerprint="timeout-checkout",
        summary="synthetic timeout",
        evidence={"source": "mock"},
    )
    second = first.model_copy(update={"service": "checkout-worker"})
    incident = store.ingest(first)
    same = store.ingest(second)
    assert same.incident_id == incident.incident_id
    assert len(same.event_ids) == 2


def test_connect_investigate_and_resolve_are_review_only() -> None:
    connection = ConnectionDefinition(
        connection_id="github-demo",
        organization_id="org-a",
        kind=ConnectorKind.GITHUB,
        target="repo/example",
    )
    bundle = ConnectService({"github-demo": MockConnector()}).collect(connection, "recent commits")
    assert bundle.items[0]["synthetic"] is True
    event = OperationalEvent(
        organization_id="org-a",
        service="api",
        event_type=OperationalEventType.ERROR,
        fingerprint="api-error",
        summary="synthetic error",
        evidence={"service": "api", "source": "mock"},
    )
    incident = InMemoryOperationalStore().ingest(event)
    investigation = DeterministicInvestigator().investigate(incident)
    proposal = ReviewOnlyResolver().propose(investigation)
    assert proposal["status"] == "REVIEW_REQUIRED"
    assert proposal["applied"] is False


def test_investigator_preserves_external_sources_without_authorizing() -> None:
    event = OperationalEvent(
        organization_id="org-a",
        service="api",
        event_type=OperationalEventType.UNAVAILABLE,
        fingerprint="api-down",
        summary="API unavailable",
    )
    incident = InMemoryOperationalStore().ingest(event)
    bundle = EvidenceBundle(
        organization_id="org-a",
        source="firecrawl",
        items=(
            {
                "url": "https://www.cisa.gov/advisory",
                "evidence_hash": "abc",
                "authorization": False,
            },
        ),
    )
    report = DeterministicInvestigator().investigate(incident, (bundle,))
    assert report.evidence[-1]["url"] == "https://www.cisa.gov/advisory"
    assert report.evidence[-1]["authorization"] is False
