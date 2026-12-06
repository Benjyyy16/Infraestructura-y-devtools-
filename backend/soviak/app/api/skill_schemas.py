from datetime import datetime
from enum import StrEnum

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


class SkillDraftResponse(BaseModel):
    name: str
    objective: str
    systems: list[str]
    guardrails: list[str]
    steps: list[str]
    readiness: int = Field(ge=0, le=100)
    ready: bool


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
