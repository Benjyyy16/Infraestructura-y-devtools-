from decimal import Decimal
from uuid import uuid4

from soviak.app.application.budget import InMemoryBudgetLedger


def test_budget_reservation_is_idempotent() -> None:
    ledger = InMemoryBudgetLedger()
    action_id = uuid4()
    first = ledger.reserve(
        action_id,
        "agent-1",
        "org-acme",
        Decimal("2.00"),
        agent_limit=Decimal("10.00"),
        organization_limit=Decimal("10.00"),
    )
    second = ledger.reserve(
        action_id,
        "agent-1",
        "org-acme",
        Decimal("2.00"),
        agent_limit=Decimal("10.00"),
        organization_limit=Decimal("10.00"),
    )
    assert first == second
    assert ledger.snapshot("agent-1", "org-acme").agent_spent == Decimal("2.00")


def test_budget_reservation_fails_closed_at_limit() -> None:
    ledger = InMemoryBudgetLedger()
    result = ledger.reserve(
        uuid4(),
        "agent-1",
        "org-acme",
        Decimal("11.00"),
        agent_limit=Decimal("10.00"),
        organization_limit=Decimal("10.00"),
    )
    assert result.accepted is False


def test_budget_reservation_rejects_id_reuse_with_changed_amount() -> None:
    ledger = InMemoryBudgetLedger()
    action_id = uuid4()
    ledger.reserve(
        action_id,
        "agent-1",
        "org-acme",
        Decimal("2.00"),
        agent_limit=Decimal("10.00"),
        organization_limit=Decimal("10.00"),
    )
    result = ledger.reserve(
        action_id,
        "agent-1",
        "org-acme",
        Decimal("3.00"),
        agent_limit=Decimal("10.00"),
        organization_limit=Decimal("10.00"),
    )
    assert result.accepted is False
    assert result.reason == "action id conflict"

