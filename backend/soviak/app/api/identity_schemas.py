from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from ..domain.identity import Organization, OrganizationMembership, Role, User


class OrganizationCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    organization_id: str = Field(
        min_length=2,
        max_length=64,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{1,63}$",
    )
    name: str = Field(min_length=2, max_length=160)
    corporate_domain: str | None = Field(default=None, max_length=253)


class InvitationCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=256)
    role: Role
    expires_in_hours: int = Field(default=72, ge=1, le=168)


class InvitationResponse(BaseModel):
    invitation_id: str
    organization_id: str
    email: str
    role: Role
    expires_at: datetime
    invite_token: str


class InvitationAcceptRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    invite_token: str = Field(min_length=32, max_length=512)


class MemberRolePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Role


class LogoutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revoke_remote: bool = False


class LogoutResponse(BaseModel):
    local_session_closed: bool = True
    remote_refresh_tokens_revoked: bool = False


class UserResponse(BaseModel):
    user: User


class OrganizationResponse(BaseModel):
    organization: Organization


class OrganizationListResponse(BaseModel):
    organizations: list[Organization]


class MemberListResponse(BaseModel):
    members: list[OrganizationMembership]


class MembershipResponse(BaseModel):
    membership: OrganizationMembership
