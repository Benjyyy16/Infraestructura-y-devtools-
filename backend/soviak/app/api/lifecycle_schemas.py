from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from ..domain.deployment import DeploymentGateRecord
from ..domain.evaluation import EvaluationReport, EvaluationSuite
from ..domain.registry import AgentVersion


class AgentVersionListResponse(BaseModel):
    versions: list[AgentVersion]


class EvaluationSuiteResponse(BaseModel):
    suite: EvaluationSuite


class EvaluationRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    organization_id: str = Field(min_length=1, max_length=64)
    agent_id: str = Field(min_length=1, max_length=64)
    agent_version: str = Field(min_length=1, max_length=64)
    suite_id: str = Field(min_length=1, max_length=64)


class EvaluationResponse(BaseModel):
    report: EvaluationReport


class DeploymentValidationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    organization_id: str = Field(min_length=1, max_length=64)
    agent_id: str = Field(min_length=1, max_length=64)
    agent_version: str = Field(min_length=1, max_length=64)
    evaluation_id: UUID


class DeploymentApprovalRequest(DeploymentValidationRequest):
    approved_by: str = Field(min_length=1, max_length=120)


class DeploymentResponse(BaseModel):
    deployment: DeploymentGateRecord
