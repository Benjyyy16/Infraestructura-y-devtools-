"""Explainable decision domain models for the Policy Engine.

Extends Phase 01 ``Decision`` without modifying it. A ``DecisionExplanation``
carries the full, human-readable rationale required by the spec. It must never
expose secrets or sensitive data.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from .contracts import DecisionOutcome


class ReasonCode(StrEnum):
    # ALLOW
    EXPLICIT_ALLOW = "explicit_allow"
    # DENY
    INVALID_REQUEST = "invalid_request"
    POLICY_MISSING = "policy_missing"
    POLICY_INVALID = "policy_invalid"
    POLICY_INACTIVE = "policy_inactive"
    TOOL_DENIED = "tool_denied"
    OPERATION_DENIED = "operation_denied"
    TOOL_NOT_ALLOWED = "tool_not_allowed"
    TOOL_NOT_REGISTERED = "tool_not_registered"
    OPERATION_NOT_ALLOWED = "operation_not_allowed"
    ARGUMENT_REJECTED = "argument_rejected"
    COST_EXCEEDS_ACTION_LIMIT = "cost_exceeds_action_limit"
    COST_UNVERIFIED = "cost_unverified"
    BUDGET_EXHAUSTED = "budget_exhausted"
    AGENT_BUDGET_EXHAUSTED = "agent_budget_exhausted"
    ORGANIZATION_BUDGET_EXHAUSTED = "organization_budget_exhausted"
    BUDGET_RESERVATION_FAILED = "budget_reservation_failed"
    RATE_LIMIT_EXCEEDED = "rate_limit_exceeded"
    ORG_MISMATCH = "org_mismatch"
    AGENT_MISMATCH = "agent_mismatch"
    INTERNAL_ERROR = "internal_error"
    DUPLICATE_REQUEST = "duplicate_request"
    # REVIEW
    HUMAN_APPROVAL_REQUIRED = "human_approval_required"
    # REROUTE
    ALTERNATIVE_AVAILABLE = "alternative_available"
    ALTERNATIVE_NOT_AUTHORIZED = "alternative_not_authorized"


class RuleEvaluation(BaseModel):
    model_config = ConfigDict(frozen=True)

    rule: str = Field(min_length=1, max_length=120)
    passed: bool
    detail: str = Field(default="", max_length=300)


class DecisionExplanation(BaseModel):
    """Full, auditable decision record. No secrets in any field."""

    model_config = ConfigDict(frozen=True)

    decision_id: UUID = Field(default_factory=uuid4)
    action_id: UUID
    agent_id: str = Field(min_length=1, max_length=64)
    outcome: DecisionOutcome
    reason_code: ReasonCode
    explanation: str = Field(min_length=1, max_length=500)
    policy_id: str | None = None
    policy_version: int | None = None
    rules_evaluated: tuple[RuleEvaluation, ...] = ()
    alternatives: tuple[str, ...] = ()
    evaluated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    evaluation_ms: float = Field(ge=0)
