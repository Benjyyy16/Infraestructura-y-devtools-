from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class SkillChannel(StrEnum):
    WEB = "web"
    WHATSAPP = "whatsapp"
    VOICE = "voice"


class SkillStudioSessionCreate(BaseModel):
    channel: SkillChannel = SkillChannel.WEB


class SkillStudioMessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=2_000)


class SkillMessageResponse(BaseModel):
    role: str
    content: str
    created_at: datetime


class SkillExecutionContract(BaseModel):
    model_config = ConfigDict(frozen=True)

    policy_id: str
    policy_version: int = Field(ge=1)
    agent_id: str
    organization_id: str
    allowed_tools: tuple[str, ...] = ()
    approval_tools: tuple[str, ...] = ()
    denied_tools: tuple[str, ...] = ()
    allowed_operations: tuple[str, ...] = ()
    approval_operations: tuple[str, ...] = ()
    rules: tuple[str, ...] = ()
    baseline_controls: tuple[str, ...] = ()
    engineering_structure: tuple[str, ...] = ()
    acceptance_criteria: tuple[str, ...] = ()
    verification_checks: tuple[str, ...] = ()
    child_skill_ids: tuple[str, ...] = ()
    max_actions_per_minute: int = Field(default=30, ge=1, le=10_000)
    human_approval_required: bool = False
    contract_hash: str = Field(min_length=64, max_length=64)
    enforcement: str = "soviak.execution_gateway"


class SkillDraftResponse(BaseModel):
    name: str
    objective: str
    systems: list[str]
    guardrails: list[str]
    steps: list[str]
    readiness: int = Field(ge=0, le=100)
    ready: bool
    child_skill_ids: tuple[str, ...] = ()
    contract: SkillExecutionContract | None = None


class PublishedSkillResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    version: int
    published_at: datetime
    draft: SkillDraftResponse


class SkillStudioSessionResponse(BaseModel):
    session_id: str
    channel: SkillChannel
    status: str
    created_at: datetime
    updated_at: datetime
    messages: list[SkillMessageResponse]
    draft: SkillDraftResponse
    published_versions: list[PublishedSkillResponse]


class SkillStudioSessionListResponse(BaseModel):
    sessions: list[SkillStudioSessionResponse]


class SkillLibraryEntry(BaseModel):
    model_config = ConfigDict(frozen=True)

    skill_id: str
    name: str
    objective: str
    systems: tuple[str, ...] = ()
    version: int = Field(ge=1)
    published_at: datetime
    child_skill_ids: tuple[str, ...] = ()
    contract_hash: str = Field(min_length=64, max_length=64)
    status: str = "canonical"
    canonical_skill_id: str | None = None
    homologated_skill_ids: tuple[str, ...] = ()


class SkillLibraryResponse(BaseModel):
    skills: list[SkillLibraryEntry]


class SkillCompositionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    child_skill_ids: list[str] = Field(min_length=1, max_length=8)


class SkillHomologationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    canonical_skill_id: str = Field(min_length=1, max_length=120)


class SkillHomologationResponse(BaseModel):
    message: str
    source: SkillLibraryEntry
    canonical: SkillLibraryEntry


class SkillExecutionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool: str = Field(min_length=1, max_length=120, pattern=r"^[A-Za-z0-9_.:-]+$")
    operation: str = Field(min_length=1, max_length=120, pattern=r"^[A-Za-z0-9_.:-]+$")
    arguments: dict[str, Any] = Field(default_factory=dict)
    trusted_cost: Decimal | None = Field(default=None, ge=0, decimal_places=2)


class SkillExecutionResponse(BaseModel):
    contract: SkillExecutionContract
    workflow_id: str
    result: dict[str, Any]
