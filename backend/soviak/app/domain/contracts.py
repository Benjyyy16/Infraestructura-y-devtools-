from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator


class DecisionOutcome(StrEnum):
    ALLOW = "ALLOW"
    DENY = "DENY"
    REVIEW = "REVIEW"
    REROUTE = "REROUTE"


class AgentStatus(StrEnum):
    ACTIVE = "active"
    REVOKED = "revoked"


class Agent(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=120)
    public_key: str = Field(min_length=32, max_length=256)
    status: AgentStatus = AgentStatus.ACTIVE


class AgentPassport(BaseModel):
    model_config = ConfigDict(frozen=True)

    passport_id: UUID = Field(default_factory=uuid4)
    agent_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    subject_public_key: str = Field(min_length=32, max_length=256)
    permissions: frozenset[str] = Field(min_length=1)
    expires_at: datetime
    budget_limit: Decimal = Field(ge=0, decimal_places=2)
    issuer: str = Field(min_length=1, max_length=64)
    signature: str = Field(min_length=16, max_length=256)
    revoked_at: datetime | None = None

    @field_validator("expires_at")
    @classmethod
    def timezone_required(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("expires_at must include timezone")
        return value.astimezone(UTC)


class ActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: UUID = Field(default_factory=uuid4)
    agent_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    tool: str = Field(min_length=1, max_length=120, pattern=r"^[A-Za-z0-9_.:-]+$")
    operation: str = Field(min_length=1, max_length=120, pattern=r"^[A-Za-z0-9_.:-]+$")
    arguments: dict[str, Any] = Field(default_factory=dict)
    estimated_cost: Decimal = Field(default=Decimal("0"), ge=0, decimal_places=2)


class Policy(BaseModel):
    model_config = ConfigDict(frozen=True)

    policy_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    allowed_tools: frozenset[str] = frozenset()
    allowed_operations: frozenset[str] = frozenset()
    max_cost: Decimal = Field(default=Decimal("0"), ge=0, decimal_places=2)


class Decision(BaseModel):
    model_config = ConfigDict(frozen=True)

    outcome: DecisionOutcome
    reason: str = Field(min_length=1, max_length=500)
    policy_id: str
    request_id: UUID


class AuditEvent(BaseModel):
    model_config = ConfigDict(frozen=True)

    event_id: UUID = Field(default_factory=uuid4)
    event_type: str = Field(min_length=1, max_length=64)
    request_id: UUID | None = None
    agent_id: str | None = None
    outcome: DecisionOutcome | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
