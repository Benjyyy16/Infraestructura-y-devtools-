"""Unit tests for the deterministic Policy Engine (Phase 02)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from soviak.app.application.policy_engine import PolicyEngine
from soviak.app.domain.contracts import ActionRequest, DecisionOutcome
from soviak.app.domain.decision import ReasonCode
from soviak.app.domain.policy import ArgumentConstraint, PolicyDocument

ORG = "org-acme"
ENGINE = PolicyEngine()


def _policy(**overrides) -> PolicyDocument:
    base = dict(
        policy_id="pol-default",
        version=1,
        organization_id=ORG,
        allowed_tools=frozenset({"search"}),
        allowed_operations=frozenset({"read"}),
    )
    base.update(overrides)
    return PolicyDocument(**base)


def _request(**overrides) -> ActionRequest:
    base = dict(agent_id="agent-1", tool="search", operation="read")
    base.update(overrides)
    return ActionRequest(**base)


def _eval(request, policy, **kw):
    kw.setdefault("organization_id", ORG)
    return ENGINE.evaluate(request, policy, **kw)


def test_allowed_action():
    d = _eval(_request(), _policy())
    assert d.outcome is DecisionOutcome.ALLOW
    assert d.reason_code is ReasonCode.EXPLICIT_ALLOW


def test_explicit_deny_prevails_over_allow():
    pol = _policy(denied_tools=frozenset({"search"}))
    d = _eval(_request(), pol)
    assert d.outcome is DecisionOutcome.DENY
    assert d.reason_code is ReasonCode.TOOL_DENIED


def test_denied_operation():
    pol = _policy(denied_operations=frozenset({"read"}))
    d = _eval(_request(), pol)
    assert d.outcome is DecisionOutcome.DENY
    assert d.reason_code is ReasonCode.OPERATION_DENIED


def test_unknown_tool_denied_without_alternative():
    d = _eval(_request(tool="unknown_tool"), _policy())
    assert d.outcome is DecisionOutcome.DENY
    assert d.reason_code is ReasonCode.TOOL_NOT_ALLOWED


def test_unknown_tool_reroutes_with_alternative():
    pol = _policy(alternatives=("search",))
    d = _eval(_request(tool="unknown_tool"), pol)
    assert d.outcome is DecisionOutcome.REROUTE
    assert d.reason_code is ReasonCode.ALTERNATIVE_AVAILABLE
    assert d.alternatives == ("search",)


def test_reroute_alternative_is_evaluated_again():
    pol = _policy(alternatives=("search",))
    first = _eval(_request(tool="unknown_tool"), pol)
    second = ENGINE.evaluate_alternative(
        _request(tool="unknown_tool"), pol, "search", organization_id=ORG
    )
    assert first.outcome is DecisionOutcome.REROUTE
    assert second.outcome is DecisionOutcome.ALLOW


def test_unauthorized_alternative_is_denied():
    pol = _policy(alternatives=("other",))
    d = _eval(_request(tool="unknown_tool"), pol)
    assert d.outcome is DecisionOutcome.DENY
    assert d.reason_code is ReasonCode.ALTERNATIVE_NOT_AUTHORIZED


def test_reroute_never_bypasses_prohibition():
    pol = _policy(denied_tools=frozenset({"search"}), alternatives=("search",))
    d = _eval(_request(), pol)
    assert d.outcome is DecisionOutcome.DENY
    assert d.reason_code is ReasonCode.TOOL_DENIED


def test_invalid_arguments_denied():
    pol = _policy(
        argument_constraints=(ArgumentConstraint(name="limit", max_value=Decimal("100")),)
    )
    d = _eval(_request(arguments={"limit": 999}), pol)
    assert d.outcome is DecisionOutcome.DENY
    assert d.reason_code is ReasonCode.ARGUMENT_REJECTED


def test_required_argument_missing_denied():
    pol = _policy(argument_constraints=(ArgumentConstraint(name="q", required=True),))
    d = _eval(_request(arguments={}), pol)
    assert d.outcome is DecisionOutcome.DENY
    assert d.reason_code is ReasonCode.ARGUMENT_REJECTED


def test_missing_policy_denies():
    d = _eval(_request(), None)
    assert d.outcome is DecisionOutcome.DENY
    assert d.reason_code is ReasonCode.POLICY_MISSING


def test_invalid_policy_denies():
    d = _eval(_request(), object())
    assert d.outcome is DecisionOutcome.DENY
    assert d.reason_code is ReasonCode.POLICY_INVALID


def test_internal_error_fails_closed(monkeypatch):
    monkeypatch.setattr(PolicyDocument, "is_active", lambda self, now: 1 / 0)
    d = _eval(_request(), _policy())
    assert d.outcome is DecisionOutcome.DENY
    assert d.reason_code is ReasonCode.INTERNAL_ERROR


def test_expired_policy_denies():
    past = datetime.now(UTC) - timedelta(days=1)
    pol = _policy(not_after=past)
    d = _eval(_request(), pol)
    assert d.outcome is DecisionOutcome.DENY
    assert d.reason_code is ReasonCode.POLICY_INACTIVE


def test_not_yet_valid_policy_denies():
    future = datetime.now(UTC) + timedelta(days=1)
    pol = _policy(not_before=future)
    d = _eval(_request(), pol)
    assert d.outcome is DecisionOutcome.DENY
    assert d.reason_code is ReasonCode.POLICY_INACTIVE


def test_per_action_cost_exceeded_denies():
    pol = _policy(max_cost_per_action=Decimal("1.00"))
    d = _eval(_request(estimated_cost=Decimal("5.00")), pol, trusted_cost=Decimal("5.00"))
    assert d.outcome is DecisionOutcome.DENY
    assert d.reason_code is ReasonCode.COST_EXCEEDS_ACTION_LIMIT


def test_budgeted_action_without_trusted_cost_denies():
    pol = _policy(max_cost_per_action=Decimal("10.00"))
    d = _eval(_request(estimated_cost=Decimal("1.00")), pol)
    assert d.outcome is DecisionOutcome.DENY
    assert d.reason_code is ReasonCode.COST_UNVERIFIED


def test_cumulative_budget_exhausted_denies():
    pol = _policy(cumulative_budget=Decimal("10.00"))
    d = _eval(
        _request(estimated_cost=Decimal("6.00")),
        pol,
        cumulative_spent=Decimal("5.00"),
        trusted_cost=Decimal("6.00"),
    )
    assert d.outcome is DecisionOutcome.DENY
    assert d.reason_code is ReasonCode.BUDGET_EXHAUSTED


def test_agent_budget_exhausted_denies():
    pol = _policy(max_cost_per_agent=Decimal("10.00"))
    d = _eval(
        _request(estimated_cost=Decimal("6.00")),
        pol,
        agent_spent=Decimal("5.00"),
        trusted_cost=Decimal("6.00"),
    )
    assert d.outcome is DecisionOutcome.DENY
    assert d.reason_code is ReasonCode.AGENT_BUDGET_EXHAUSTED


def test_organization_budget_exhausted_denies():
    pol = _policy(max_cost_per_organization=Decimal("10.00"))
    d = _eval(
        _request(estimated_cost=Decimal("6.00")),
        pol,
        organization_spent=Decimal("5.00"),
        trusted_cost=Decimal("6.00"),
    )
    assert d.outcome is DecisionOutcome.DENY
    assert d.reason_code is ReasonCode.ORGANIZATION_BUDGET_EXHAUSTED


def test_rate_limit_exceeded_denies():
    from soviak.app.domain.policy import RateLimit

    pol = _policy(rate_limit=RateLimit(max_calls=2, per_seconds=60))
    d = _eval(_request(), pol, calls_in_window=2)
    assert d.outcome is DecisionOutcome.DENY
    assert d.reason_code is ReasonCode.RATE_LIMIT_EXCEEDED


def test_human_approval_required_review():
    pol = _policy(requires_human_approval=True)
    d = _eval(_request(), pol)
    assert d.outcome is DecisionOutcome.REVIEW
    assert d.reason_code is ReasonCode.HUMAN_APPROVAL_REQUIRED


def test_organization_separation():
    d = _eval(_request(), _policy(), organization_id="org-other")
    assert d.outcome is DecisionOutcome.DENY
    assert d.reason_code is ReasonCode.ORG_MISMATCH


def test_agent_scope_mismatch():
    pol = _policy(agent_id="agent-2")
    d = _eval(_request(agent_id="agent-1"), pol)
    assert d.outcome is DecisionOutcome.DENY
    assert d.reason_code is ReasonCode.AGENT_MISMATCH


def test_decision_is_deterministic():
    req, pol = _request(), _policy()
    a = _eval(req, pol)
    b = _eval(req, pol)
    assert (a.outcome, a.reason_code) == (b.outcome, b.reason_code)
    assert a.rules_evaluated == b.rules_evaluated


def test_explanation_has_audit_fields():
    d = _eval(_request(), _policy())
    assert d.policy_id == "pol-default"
    assert d.policy_version == 1
    assert d.evaluation_ms >= 0
    assert d.evaluated_at.tzinfo is not None
    assert d.rules_evaluated


@pytest.mark.parametrize("bad", [{"weird__key": 1}, {"a": "x" * 10}])
def test_malicious_arguments_do_not_crash(bad):
    d = _eval(_request(arguments=bad), _policy())
    assert d.outcome in set(DecisionOutcome)


def test_non_json_argument_is_denied():
    d = _eval(_request(arguments={"value": object()}), _policy())
    assert d.outcome is DecisionOutcome.DENY
    assert d.reason_code is ReasonCode.INVALID_REQUEST


def test_argument_explanation_does_not_echo_sensitive_value():
    secret = "sensitive-token-value"
    pol = _policy(argument_constraints=(ArgumentConstraint(name="token", equals=secret),))
    d = _eval(_request(arguments={"token": "wrong"}), pol)
    assert d.outcome is DecisionOutcome.DENY
    assert secret not in d.explanation
