"""Policy-as-code domain models for the SOVIAK deterministic Policy Engine.

These models extend Phase 01 contracts WITHOUT modifying them. They describe a
declarative policy (JSON/YAML friendly) and are strictly validated by pydantic.

Security note: no `eval`, `exec` or arbitrary executable expressions are used.
Argument constraints are expressed as declarative matchers only.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_ID = r"^[A-Za-z0-9_.:-]+$"


class RiskLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class ArgumentConstraint(BaseModel):
    """Declarative constraint over a single argument. No executable code.

    Matchers are combined with AND. An argument satisfies the constraint only if
    every declared matcher passes. Unknown/missing argument + ``required`` fails.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1, max_length=120, pattern=_ID)
    required: bool = False
    forbidden: bool = False
    equals: Any | None = None
    one_of: tuple[Any, ...] | None = None
    min_value: Decimal | None = None
    max_value: Decimal | None = None
    max_length: int | None = Field(default=None, ge=0, le=100_000)

    def evaluate(self, present: bool, value: Any) -> str | None:
        """Return a failure reason string, or ``None`` when satisfied."""
        if self.forbidden and present:
            return f"argument '{self.name}' is forbidden"
        if not present:
            return f"argument '{self.name}' is required" if self.required else None
        if self.equals is not None and value != self.equals:
            return f"argument '{self.name}' does not match the required value"
        if self.one_of is not None and value not in self.one_of:
            return f"argument '{self.name}' not in allowed set"
        if self.min_value is not None or self.max_value is not None:
            try:
                numeric = Decimal(str(value))
            except (ArithmeticError, ValueError, TypeError):
                return f"argument '{self.name}' is not numeric"
            if self.min_value is not None and numeric < self.min_value:
                return f"argument '{self.name}' below minimum"
            if self.max_value is not None and numeric > self.max_value:
                return f"argument '{self.name}' above maximum"
        if self.max_length is not None:
            try:
                length = len(value)
            except TypeError:
                return f"argument '{self.name}' has no length"
            if length > self.max_length:
                return f"argument '{self.name}' exceeds max length"
        return None


class RateLimit(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    max_calls: int = Field(gt=0, le=1_000_000)
    per_seconds: int = Field(gt=0, le=86_400)


class PolicyDocument(BaseModel):
    """Declarative policy. Precedence rules live in the engine, not here."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    policy_id: str = Field(min_length=1, max_length=64, pattern=_ID)
    version: int = Field(ge=1)
    organization_id: str = Field(min_length=1, max_length=64, pattern=_ID)
    agent_id: str | None = Field(default=None, max_length=64, pattern=_ID)

    allowed_tools: frozenset[str] = frozenset()
    denied_tools: frozenset[str] = frozenset()
    allowed_operations: frozenset[str] = frozenset()
    denied_operations: frozenset[str] = frozenset()

    argument_constraints: tuple[ArgumentConstraint, ...] = ()
    risk: RiskLevel = RiskLevel.MEDIUM

    max_cost_per_action: Decimal = Field(default=Decimal("0"), ge=0, decimal_places=2)
    max_cost_per_agent: Decimal | None = Field(default=None, ge=0, decimal_places=2)
    max_cost_per_organization: Decimal | None = Field(default=None, ge=0, decimal_places=2)
    cumulative_budget: Decimal | None = Field(default=None, ge=0, decimal_places=2)
    rate_limit: RateLimit | None = None

    requires_human_approval: bool = False
    approval_tools: frozenset[str] = frozenset()
    approval_operations: frozenset[str] = frozenset()
    alternatives: tuple[str, ...] = ()

    not_before: datetime | None = None
    not_after: datetime | None = None

    @field_validator(
        "allowed_tools",
        "denied_tools",
        "allowed_operations",
        "denied_operations",
        "approval_tools",
        "approval_operations",
        "alternatives",
    )
    @classmethod
    def identifiers_are_safe(
        cls, values: frozenset[str] | tuple[str, ...]
    ) -> frozenset[str] | tuple[str, ...]:
        for value in values:
            if not isinstance(value, str) or not value or len(value) > 120:
                raise ValueError(
                    "policy identifiers must be non-empty strings of at most 120 characters"
                )
            if not re.fullmatch(_ID, value):
                raise ValueError("policy identifiers contain unsupported characters")
        return values

    @model_validator(mode="after")
    def _validate(self) -> PolicyDocument:
        for field in ("not_before", "not_after"):
            value = getattr(self, field)
            if value is not None and value.tzinfo is None:
                raise ValueError(f"{field} must be timezone-aware")
        if (
            self.not_before is not None
            and self.not_after is not None
            and self.not_after <= self.not_before
        ):
            raise ValueError("not_after must be greater than not_before")
        return self

    def is_active(self, now: datetime) -> bool:
        if self.not_before is not None and now < self.not_before:
            return False
        if self.not_after is not None and now >= self.not_after:
            return False
        return True

    @staticmethod
    def now() -> datetime:
        return datetime.now(UTC)
