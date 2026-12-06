from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from ..domain.contracts import ActionRequest
from ..domain.runtime import ActionExecutionResult, ToolDefinition, WorkflowRecord


class WorkflowStartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_id: str = Field(min_length=1, max_length=64)
    organization_id: str = Field(min_length=1, max_length=64)
    business_objective: str = Field(min_length=1, max_length=500)


class WorkflowActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: ActionRequest
    policy_id: str = Field(min_length=1, max_length=64)
    trusted_cost: Decimal | None = Field(default=None, ge=0, decimal_places=2)


class WorkflowResponse(BaseModel):
    workflow: WorkflowRecord


class ActionExecutionResponse(BaseModel):
    result: ActionExecutionResult


class ToolListResponse(BaseModel):
    tools: list[ToolDefinition]


class MetricsResponse(BaseModel):
    metrics: dict[str, object]


WorkflowId = UUID
