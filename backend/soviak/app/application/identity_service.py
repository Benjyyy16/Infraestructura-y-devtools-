from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from ..domain.contracts import AuditEvent
from ..domain.identity import (
    IdentitySession,
    Invitation,
    Organization,
    OrganizationMembership,
    Permission,
    Role,
    User,
    VerifiedDomain,
    has_permission,
)
from ..infrastructure.audit import AuditRepository
from ..infrastructure.auth_provider import AuthenticationNotConfigured, TokenVerifier
from ..infrastructure.identity_store import (
    IdentityConflict,
    IdentityNotFound,
    InMemoryIdentityRepository,
)


class AuthenticationError(RuntimeError):
    pass


class AuthorizationError(RuntimeError):
    pass


class IdentityService:
    def __init__(
        self,
        repository: InMemoryIdentityRepository,
        token_verifier: TokenVerifier,
        audit: AuditRepository,
    ) -> None:
        self.repository = repository
        self.token_verifier = token_verifier
        self.audit = audit

    def authenticate(self, id_token: str) -> IdentitySession:
        try:
            principal = self.token_verifier.verify(id_token)
            user = self.repository.users.get(principal.user_id)
            if user is None:
                user = User(
                    user_id=principal.user_id,
                    email=principal.email,
                    display_name=principal.display_name,
                )
            elif user.disabled:
                raise AuthenticationError("user is disabled")
            else:
                user = user.model_copy(
                    update={
                        "email": principal.email or user.email,
                        "display_name": principal.display_name or user.display_name,
                    }
                )
            self.repository.save_user(user)
            self._audit("auth.user_authenticated", user.user_id, {})
            return IdentitySession(principal=principal, user=user)
        except AuthenticationError:
            raise
        except AuthenticationNotConfigured:
            raise
        except Exception as exc:
            raise AuthenticationError("authentication failed") from exc

    def logout(self, session: IdentitySession, revoke_remote: bool) -> None:
        if revoke_remote:
            self.token_verifier.revoke_refresh_tokens(session.user.user_id)
        self._audit(
            "auth.logout",
            session.user.user_id,
            {"remote_revocation_requested": revoke_remote},
        )

    def create_organization(
        self,
        session: IdentitySession,
        organization: Organization,
    ) -> Organization:
        if organization.created_by != session.user.user_id:
            raise AuthorizationError("organization owner must be the authenticated user")
        created = self.repository.save_organization(organization)
        self.repository.add_membership(
            OrganizationMembership(
                organization_id=created.organization_id,
                user_id=session.user.user_id,
                role=Role.OWNER,
            )
        )
        self._audit(
            "organization.created",
            session.user.user_id,
            {"organization_id": created.organization_id, "role": Role.OWNER},
        )
        return created

    def list_organizations(self, session: IdentitySession) -> tuple[Organization, ...]:
        return self.repository.list_organizations(session.user.user_id)

    def get_organization(self, session: IdentitySession, organization_id: str) -> Organization:
        self.require_permission(session, organization_id, Permission.READ_ORGANIZATION)
        return self.repository.get_organization(organization_id)

    def list_members(
        self,
        session: IdentitySession,
        organization_id: str,
    ) -> tuple[OrganizationMembership, ...]:
        self.require_permission(session, organization_id, Permission.READ_ORGANIZATION)
        return self.repository.list_members(organization_id)

    def create_invitation(
        self,
        session: IdentitySession,
        organization_id: str,
        email: str,
        role: Role,
        expires_in_hours: int,
    ) -> tuple[Invitation, str]:
        self.require_permission(session, organization_id, Permission.MANAGE_MEMBERS)
        if role is Role.OWNER:
            raise AuthorizationError("owner role cannot be invited")
        raw_token = secrets.token_urlsafe(32)
        invitation = Invitation(
            organization_id=organization_id,
            email=email,
            role=role,
            token_hash=_hash_token(raw_token),
            expires_at=datetime.now(UTC) + timedelta(hours=expires_in_hours),
            invited_by=session.user.user_id,
        )
        created = self.repository.save_invitation(invitation)
        self._audit(
            "organization.invitation_created",
            session.user.user_id,
            {"organization_id": organization_id, "role": role},
        )
        return created, raw_token

    def accept_invitation(self, session: IdentitySession, raw_token: str) -> OrganizationMembership:
        token_hash = _hash_token(raw_token)
        invitation = self.repository.get_invitation_by_hash(token_hash)
        now = datetime.now(UTC)
        if invitation.used_at is not None or invitation.expires_at <= now:
            raise AuthorizationError("invitation is expired or already used")
        if session.user.email != invitation.email:
            raise AuthorizationError("invitation email does not match authenticated user")
        try:
            membership = self.repository.redeem_invitation(
                token_hash,
                session.user.user_id,
                session.user.email or "",
                now,
            )
        except IdentityConflict as exc:
            raise AuthorizationError("invitation could not be redeemed") from exc
        self._audit(
            "organization.invitation_accepted",
            session.user.user_id,
            {"organization_id": invitation.organization_id, "role": invitation.role},
        )
        return membership

    def change_member_role(
        self,
        session: IdentitySession,
        organization_id: str,
        member_id: str,
        role: Role,
    ) -> OrganizationMembership:
        actor = self.require_permission(session, organization_id, Permission.MANAGE_MEMBERS)
        target = self.repository.get_membership(organization_id, member_id)
        if role is Role.OWNER or target.role is Role.OWNER:
            if actor.role is not Role.OWNER:
                raise AuthorizationError("only the owner can change owner membership")
            raise AuthorizationError("owner transfer is not enabled in this MVP")
        if actor.role is Role.ADMIN and target.role is Role.ADMIN:
            raise AuthorizationError("admin cannot change another admin")
        updated = self.repository.update_role(organization_id, member_id, role)
        self._audit(
            "organization.member_role_changed",
            session.user.user_id,
            {"organization_id": organization_id, "member_id": member_id, "role": role},
        )
        return updated

    def remove_member(
        self,
        session: IdentitySession,
        organization_id: str,
        member_id: str,
    ) -> None:
        actor = self.require_permission(session, organization_id, Permission.MANAGE_MEMBERS)
        target = self.repository.get_membership(organization_id, member_id)
        if target.role is Role.OWNER and actor.role is not Role.OWNER:
            raise AuthorizationError("only the owner can remove an owner")
        if member_id == session.user.user_id:
            raise AuthorizationError("self-removal is disabled for protected membership")
        self.repository.remove_membership(organization_id, member_id)
        self._audit(
            "organization.member_removed",
            session.user.user_id,
            {"organization_id": organization_id, "member_id": member_id},
        )

    def require_permission(
        self,
        session: IdentitySession,
        organization_id: str,
        permission: Permission,
    ) -> OrganizationMembership:
        try:
            membership = self.repository.get_membership(organization_id, session.user.user_id)
        except IdentityNotFound as exc:
            raise AuthorizationError("organization access denied") from exc
        if not has_permission(membership.role, permission):
            raise AuthorizationError("organization permission denied")
        return membership

    def verify_domain(
        self,
        session: IdentitySession,
        organization_id: str,
        domain: str,
    ) -> VerifiedDomain:
        self.require_permission(session, organization_id, Permission.MANAGE_MEMBERS)
        verified = VerifiedDomain(
            organization_id=organization_id,
            domain=domain,
            verified_by=session.user.user_id,
        )
        return self.repository.save_verified_domain(verified)

    def _audit(self, event_type: str, user_id: str, payload: dict[str, object]) -> None:
        self.audit.append(AuditEvent(event_type=event_type, agent_id=user_id, payload=payload))


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
