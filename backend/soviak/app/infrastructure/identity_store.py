from __future__ import annotations

from datetime import datetime
from threading import Lock
from typing import Protocol
from uuid import UUID

from ..domain.identity import (
    Invitation,
    Organization,
    OrganizationMembership,
    Role,
    User,
    VerifiedDomain,
)


class IdentityConflict(ValueError):
    pass


class IdentityNotFound(KeyError):
    pass


class IdentityRepository(Protocol):
    def save_user(self, user: User) -> User: ...

    def get_user(self, user_id: str) -> User: ...

    def save_organization(self, organization: Organization) -> Organization: ...

    def get_organization(self, organization_id: str) -> Organization: ...

    def list_organizations(self, user_id: str) -> tuple[Organization, ...]: ...

    def add_membership(self, membership: OrganizationMembership) -> OrganizationMembership: ...

    def get_membership(self, organization_id: str, user_id: str) -> OrganizationMembership: ...

    def list_members(self, organization_id: str) -> tuple[OrganizationMembership, ...]: ...

    def update_role(
        self, organization_id: str, user_id: str, role: Role
    ) -> OrganizationMembership: ...

    def remove_membership(self, organization_id: str, user_id: str) -> None: ...

    def save_invitation(self, invitation: Invitation) -> Invitation: ...

    def get_invitation_by_hash(self, token_hash: str) -> Invitation: ...

    def redeem_invitation(
        self,
        token_hash: str,
        user_id: str,
        email: str,
        now: datetime,
    ) -> OrganizationMembership: ...

    def save_verified_domain(self, domain: VerifiedDomain) -> VerifiedDomain: ...


class InMemoryIdentityRepository:
    """Local repository. PostgreSQL adapter is introduced behind this boundary."""

    def __init__(self) -> None:
        self.users: dict[str, User] = {}
        self.organizations: dict[str, Organization] = {}
        self.memberships: dict[tuple[str, str], OrganizationMembership] = {}
        self.invitations: dict[UUID, Invitation] = {}
        self.domains: dict[tuple[str, str], VerifiedDomain] = {}
        self._lock = Lock()

    def save_user(self, user: User) -> User:
        with self._lock:
            existing = self.users.get(user.user_id)
            if existing is not None and existing.disabled:
                raise IdentityConflict("user is disabled")
            self.users[user.user_id] = user
            return user

    def get_user(self, user_id: str) -> User:
        with self._lock:
            try:
                return self.users[user_id]
            except KeyError as exc:
                raise IdentityNotFound("user not found") from exc

    def save_organization(self, organization: Organization) -> Organization:
        with self._lock:
            if organization.organization_id in self.organizations:
                raise IdentityConflict("organization identifier already exists")
            self.organizations[organization.organization_id] = organization
            return organization

    def get_organization(self, organization_id: str) -> Organization:
        with self._lock:
            try:
                return self.organizations[organization_id]
            except KeyError as exc:
                raise IdentityNotFound("organization not found") from exc

    def list_organizations(self, user_id: str) -> tuple[Organization, ...]:
        with self._lock:
            organization_ids = {
                organization_id
                for organization_id, member_user_id in self.memberships
                if member_user_id == user_id
                and self.memberships[(organization_id, member_user_id)].active
            }
            return tuple(
                self.organizations[organization_id] for organization_id in sorted(organization_ids)
            )

    def add_membership(self, membership: OrganizationMembership) -> OrganizationMembership:
        key = (membership.organization_id, membership.user_id)
        with self._lock:
            if key in self.memberships and self.memberships[key].active:
                raise IdentityConflict("membership already exists")
            self.memberships[key] = membership
            return membership

    def get_membership(self, organization_id: str, user_id: str) -> OrganizationMembership:
        with self._lock:
            membership = self.memberships.get((organization_id, user_id))
            if membership is None or not membership.active:
                raise IdentityNotFound("organization membership not found")
            return membership

    def list_members(self, organization_id: str) -> tuple[OrganizationMembership, ...]:
        with self._lock:
            return tuple(
                member
                for (member_organization_id, _), member in self.memberships.items()
                if member_organization_id == organization_id and member.active
            )

    def update_role(self, organization_id: str, user_id: str, role: Role) -> OrganizationMembership:
        with self._lock:
            current = self.memberships.get((organization_id, user_id))
            if current is None or not current.active:
                raise IdentityNotFound("organization membership not found")
            updated = current.model_copy(update={"role": role})
            self.memberships[(organization_id, user_id)] = updated
            return updated

    def remove_membership(self, organization_id: str, user_id: str) -> None:
        with self._lock:
            current = self.memberships.get((organization_id, user_id))
            if current is None or not current.active:
                raise IdentityNotFound("organization membership not found")
            if current.role is Role.OWNER:
                owners = sum(
                    member.role is Role.OWNER and member.active
                    for (org_id, _), member in self.memberships.items()
                    if org_id == organization_id
                )
                if owners <= 1:
                    raise IdentityConflict("organization must retain an owner")
            self.memberships[(organization_id, user_id)] = current.model_copy(
                update={"active": False}
            )

    def save_invitation(self, invitation: Invitation) -> Invitation:
        with self._lock:
            if any(
                item.organization_id == invitation.organization_id
                and item.email == invitation.email
                and item.used_at is None
                for item in self.invitations.values()
            ):
                raise IdentityConflict("active invitation already exists")
            self.invitations[invitation.invitation_id] = invitation
            return invitation

    def get_invitation_by_hash(self, token_hash: str) -> Invitation:
        with self._lock:
            for invitation in self.invitations.values():
                if invitation.token_hash == token_hash:
                    return invitation
        raise IdentityNotFound("invitation not found")

    def use_invitation(self, invitation_id: UUID, used_at) -> Invitation:
        with self._lock:
            invitation = self.invitations.get(invitation_id)
            if invitation is None:
                raise IdentityNotFound("invitation not found")
            if invitation.used_at is not None:
                raise IdentityConflict("invitation already used")
            updated = invitation.model_copy(update={"used_at": used_at})
            self.invitations[invitation_id] = updated
            return updated

    def redeem_invitation(
        self,
        token_hash: str,
        user_id: str,
        email: str,
        now: datetime,
    ) -> OrganizationMembership:
        with self._lock:
            invitation = next(
                (item for item in self.invitations.values() if item.token_hash == token_hash),
                None,
            )
            if invitation is None:
                raise IdentityNotFound("invitation not found")
            if invitation.used_at is not None or invitation.expires_at <= now:
                raise IdentityConflict("invitation is expired or already used")
            if invitation.email != email:
                raise IdentityConflict("invitation email does not match user")
            key = (invitation.organization_id, user_id)
            if key in self.memberships and self.memberships[key].active:
                raise IdentityConflict("membership already exists")
            membership = OrganizationMembership(
                organization_id=invitation.organization_id,
                user_id=user_id,
                role=invitation.role,
            )
            self.memberships[key] = membership
            self.invitations[invitation.invitation_id] = invitation.model_copy(
                update={"used_at": now}
            )
            return membership

    def save_verified_domain(self, domain: VerifiedDomain) -> VerifiedDomain:
        with self._lock:
            self.domains[(domain.organization_id, domain.domain)] = domain
            return domain
