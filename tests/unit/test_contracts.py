from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError
from soviak.app.domain.contracts import ActionRequest, AgentPassport


def test_action_request_rejects_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        ActionRequest(agent_id="agent-1", tool="mock", operation="echo", unexpected=True)


def test_passport_requires_timezone() -> None:
    with pytest.raises(ValidationError):
        AgentPassport(
            agent_id="agent-1",
            subject_public_key="x" * 32,
            permissions={"mock:echo"},
            expires_at=datetime.now(),
            budget_limit=Decimal("1"),
            issuer="local",
            signature="s" * 16,
        )


def test_passport_contract_accepts_utc_expiration() -> None:
    passport = AgentPassport(
        agent_id="agent-1",
        subject_public_key="x" * 32,
        permissions={"mock:echo"},
        expires_at=datetime.now(UTC) + timedelta(hours=1),
        budget_limit=Decimal("1"),
        issuer="local",
        signature="s" * 16,
    )
    assert passport.expires_at.tzinfo is not None
