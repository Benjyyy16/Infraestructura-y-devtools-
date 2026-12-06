from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from .decision import DecisionExplanation
from .policy import ArgumentConstraint, RiskLevel


class WorkflowState(StrEnum):
    CREATED = "CREATED"
    RUNNING = "RUNNING"
    BLOCKED = "BLOCKED"
    REROUTING = "REROUTING"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class ExecutionStatus(StrEnum):
    BLOCKED = "blocked"
    REROUTED = "rerouted"
    WAITING_APPROVAL = "waiting_approval"
    EXECUTED = "executed"
    FAILED = "failed"


class ToolDefinition(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1, max_length=120, pattern=r"^[A-Za-z0-9_.:-]+$")
    operations: frozenset[str] = Field(min_length=1)
    capabilities: frozenset[str] = frozenset()
    objective_tag: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.:-]+$")
    risk: RiskLevel = RiskLevel.MEDIUM
    argument_constraints: tuple[ArgumentConstraint, ...] = ()
    alternatives: tuple[str, ...] = ()
    alternative_operations: dict[str, str] = Field(default_factory=dict)
    provider: str = Field(default="mock", min_length=1, max_length=64)


class ExecutionContext(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    workflow_id: UUID
    agent_id: str = Field(min_length=1, max_length=64)
    organization_id: str = Field(min_length=1, max_length=64)
    business_objective: str = Field(min_length=1, max_length=500)
    parent_action_id: UUID | None = None
    risk: RiskLevel = RiskLevel.MEDIUM


class WorkflowAction(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    action_id: UUID = Field(default_factory=uuid4)
    parent_action_id: UUID | None = None
    requested_tool: str
    executed_tool: str | None = None
    operation: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    decision: DecisionExplanation
    execution_status: ExecutionStatus
    alternative_actions: tuple[str, ...] = ()
    risk: RiskLevel = RiskLevel.MEDIUM
    execution_cost: Decimal = Field(default=Decimal("0"), ge=0, decimal_places=2)
    latency_ms: float = Field(default=0.0, ge=0)
    output: dict[str, Any] | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class WorkflowRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    workflow_id: UUID = Field(default_factory=uuid4)
    agent_id: str = Field(min_length=1, max_length=64)
    organization_id: str = Field(min_length=1, max_length=64)
    business_objective: str = Field(min_length=1, max_length=500)
    state: WorkflowState = WorkflowState.CREATED
    actions: tuple[WorkflowAction, ...] = ()
    audit_trace: tuple[UUID, ...] = ()
    pending_approval_action_id: UUID | None = None
    total_cost: Decimal = Field(default=Decimal("0"), ge=0, decimal_places=2)
    total_latency_ms: float = Field(default=0.0, ge=0)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ActionExecutionResult(BaseModel):
    workflow: WorkflowRecord
    action: WorkflowAction

