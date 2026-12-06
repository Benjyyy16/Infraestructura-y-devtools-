from datetime import UTC, datetime, timedelta

from soviak.app.application.idempotency import InMemoryIdempotencyStore
from soviak.app.application.policy_engine import PolicyEngine
from soviak.app.application.policy_service import PolicyService
from soviak.app.domain.contracts import ActionRequest, DecisionOutcome
from soviak.app.domain.decision import ReasonCode
from soviak.app.domain.policy import PolicyDocument
from soviak.app.infrastructure.policy_store import InMemoryPolicyRepository


def _service() -> tuple[PolicyService, PolicyDocument]:
    repository = InMemoryPolicyRepository()
    policy = PolicyDocument(
        policy_id="pol-service",
        version=1,
        organization_id="org-acme",
        allowed_tools=frozenset({"search"}),
        allowed_operations=frozenset({"read"}),
    )
    repository.save(policy)
    return PolicyService(repository, PolicyEngine(), InMemoryIdempotencyStore()), policy


def test_missing_policy_denies_through_service() -> None:
    service, _ = _service()
    request = ActionRequest(agent_id="agent-1", tool="search", operation="read")
    decision = service.evaluate(request, "missing", "org-acme")
    assert decision.outcome is DecisionOutcome.DENY
    assert decision.reason_code is ReasonCode.POLICY_MISSING


def test_duplicate_request_returns_same_decision() -> None:
    service, _ = _service()
    request = ActionRequest(agent_id="agent-1", tool="search", operation="read")
    first = service.evaluate(request, "pol-service", "org-acme")
    second = service.evaluate(request, "pol-service", "org-acme")
    assert first == second


def test_duplicate_request_with_changed_payload_denies() -> None:
    service, _ = _service()
    request = ActionRequest(agent_id="agent-1", tool="search", operation="read")
    service.evaluate(request, "pol-service", "org-acme")
    changed = request.model_copy(update={"operation": "write"})
    decision = service.evaluate(changed, "pol-service", "org-acme")
    assert decision.outcome is DecisionOutcome.DENY
    assert decision.reason_code is ReasonCode.DUPLICATE_REQUEST


def test_expired_policy_is_denied() -> None:
    service, _ = _service()
    expired = PolicyDocument(
        policy_id="pol-expired",
        version=1,
        organization_id="org-acme",
        allowed_tools=frozenset({"search"}),
        allowed_operations=frozenset({"read"}),
        not_after=datetime.now(UTC) - timedelta(minutes=1),
    )
    service.repository.save(expired)
    request = ActionRequest(agent_id="agent-1", tool="search", operation="read")
    decision = service.evaluate(request, "pol-expired", "org-acme")
    assert decision.reason_code is ReasonCode.POLICY_INACTIVE

