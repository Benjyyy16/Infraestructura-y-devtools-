from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..domain.contracts import ActionRequest
from ..domain.decision import DecisionExplanation
from ..domain.policy import PolicyDocument


class PolicyTextRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: Literal["json", "yaml"]
    content: str = Field(min_length=1, max_length=100_000)


class PolicyValidationResponse(BaseModel):
    valid: bool
    policy: PolicyDocument | None = None
    errors: list[str] = Field(default_factory=list)


class PolicyEvaluationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    policy_id: str = Field(min_length=1, max_length=64)
    organization_id: str = Field(min_length=1, max_length=64)
    action: ActionRequest
    cumulative_spent: Decimal = Field(default=Decimal("0"), ge=0, decimal_places=2)
    agent_spent: Decimal = Field(default=Decimal("0"), ge=0, decimal_places=2)
    organization_spent: Decimal = Field(default=Decimal("0"), ge=0, decimal_places=2)
    calls_in_window: int = Field(default=0, ge=0)
    trusted_cost: Decimal | None = Field(default=None, ge=0, decimal_places=2)
    now: datetime | None = None


class PolicyEvaluationResponse(BaseModel):
    decision: DecisionExplanation

