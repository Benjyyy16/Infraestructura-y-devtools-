from __future__ import annotations

import re
from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

_ID = r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$"
_EMAIL = r"^[^@\s]{1,128}@[^@\s]{1,128}\.[^@\s]{1,64}$"


class Role(StrEnum):
    OWNER = "OWNER"
    ADMIN = "ADMIN"
    ENGINEER = "ENGINEER"
    APPROVER = "APPROVER"
    VIEWER = "VIEWER"


class Permission(StrEnum):
    READ_ORGANIZATION = "organization:read"
    MANAGE_MEMBERS = "organization:manage_members"
    MANAGE_POLICIES = "organization:manage_policies"
    MANAGE_INTEGRATIONS = "organization:manage_integrations"
    OPERATE_INFRASTRUCTURE = "infrastructure:operate"
    INVESTIGATE = "incidents:investigate"
    RUN_EVALUATIONS = "evaluations:run"
    REQUEST_DEPLOYMENTS = "deployments:request"
    APPROVE_DEPLOYMENTS = "deployments:approve"
    READ_RESOURCES = "resources:read"


ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.OWNER: frozenset(Permission),
    Role.ADMIN: frozenset(
        {
            Permission.READ_ORGANIZATION,
            Permission.MANAGE_MEMBERS,
            Permission.MANAGE_POLICIES,
            Permission.MANAGE_INTEGRATIONS,
            Permission.OPERATE_INFRASTRUCTURE,
            Permission.INVESTIGATE,
            Permission.RUN_EVALUATIONS,
            Permission.REQUEST_DEPLOYMENTS,
            Permission.READ_RESOURCES,
        }
    ),
    Role.ENGINEER: frozenset(
        {
            Permission.READ_ORGANIZATION,
            Permission.INVESTIGATE,
            Permission.RUN_EVALUATIONS,
            Permission.REQUEST_DEPLOYMENTS,
            Permission.READ_RESOURCES,
        }
    ),
    Role.APPROVER: frozenset(
        {
            Permission.READ_ORGANIZATION,
            Permission.APPROVE_DEPLOYMENTS,
            Permission.READ_RESOURCES,
        }
    ),
    Role.VIEWER: frozenset({Permission.READ_ORGANIZATION, Permission.READ_RESOURCES}),
}


class Principal(BaseModel):
    """Identity claims verified by the official Firebase Admin SDK."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    user_id: str = Field(min_length=1, max_length=128)
    email: str | None = Field(default=None, max_length=256)
    display_name: str | None = Field(default=None, max_length=200)
    issuer: str = Field(min_length=1, max_length=300)
    audience: str = Field(min_length=1, max_length=200)
    auth_time: int = Field(ge=0)


class User(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    user_id: str = Field(min_length=1, max_length=128)
    email: str | None = Field(default=None, max_length=256)
    display_name: str | None = Field(default=None, max_length=200)
    identity_provider: str = Field(default="google", max_length=64)
    disabled: bool = False
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip().lower()
        if not re.fullmatch(_EMAIL, normalized):
            raise ValueError("email is invalid")
        return normalized


class Organization(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    organization_id: str = Field(min_length=2, max_length=64, pattern=_ID)
    name: str = Field(min_length=2, max_length=160)
    corporate_domain: str | None = Field(default=None, max_length=253)
    created_by: str = Field(min_length=1, max_length=128)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("corporate_domain")
    @classmethod
    def normalize_domain(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip().lower().rstrip(".")
        if not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?", normalized):
            raise ValueError("corporate domain is invalid")
        return normalized


class OrganizationMembership(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    membership_id: UUID = Field(default_factory=uuid4)
    organization_id: str = Field(min_length=2, max_length=64, pattern=_ID)
    user_id: str = Field(min_length=1, max_length=128)
    role: Role
    active: bool = True
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class Invitation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    invitation_id: UUID = Field(default_factory=uuid4)
    organization_id: str = Field(min_length=2, max_length=64, pattern=_ID)
    email: str = Field(max_length=256)
    role: Role
    token_hash: str = Field(min_length=64, max_length=64)
    expires_at: datetime
    invited_by: str = Field(min_length=1, max_length=128)
    used_at: datetime | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not re.fullmatch(_EMAIL, normalized):
            raise ValueError("email is invalid")
        return normalized

    @field_validator("expires_at")
    @classmethod
    def timezone_required(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("expires_at must include timezone")
        return value.astimezone(UTC)


class VerifiedDomain(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    organization_id: str = Field(min_length=2, max_length=64, pattern=_ID)
    domain: str = Field(min_length=3, max_length=253)
    verified_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    verified_by: str = Field(min_length=1, max_length=128)


class IdentitySession(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    principal: Principal
    user: User


def has_permission(role: Role, permission: Permission) -> bool:
    return permission in ROLE_PERMISSIONS[role]
