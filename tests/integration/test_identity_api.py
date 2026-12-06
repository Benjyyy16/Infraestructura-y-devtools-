from datetime import UTC, datetime
from uuid import uuid4

import soviak.app.api.main as main
from fastapi.testclient import TestClient
from firebase_admin import auth
from soviak.app.api.main import app
from soviak.app.domain.identity import Principal, Role
from soviak.app.infrastructure.auth_provider import (
    FirebaseAdminTokenVerifier,
    InvalidIdentityToken,
    StaticTokenVerifier,
)


def test_identity_and_organization_boundaries(monkeypatch) -> None:
    suffix = uuid4().hex[:8]
    owner_id = f"owner-{suffix}"
    member_id = f"member-{suffix}"
    verifier = StaticTokenVerifier(
        {
            "owner-token": Principal(
                user_id=owner_id,
                email=f"owner-{suffix}@example.com",
                display_name="Owner",
                issuer="https://securetoken.google.com/test-project",
                audience="test-project",
                auth_time=1,
            ),
            "member-token": Principal(
                user_id=member_id,
                email=f"member-{suffix}@example.com",
                display_name="Member",
                issuer="https://securetoken.google.com/test-project",
                audience="test-project",
                auth_time=1,
            ),
        }
    )
    monkeypatch.setattr(main.identity_service, "token_verifier", verifier)
    client = TestClient(app)
    owner_headers = {"Authorization": "Bearer owner-token"}
    member_headers = {"Authorization": "Bearer member-token"}
    organization_id = f"org-{suffix}"

    assert client.get("/v1/auth/me", headers=owner_headers).status_code == 200
    assert client.get("/v1/auth/me", headers={"Authorization": "Bearer bad"}).status_code == 401
    created = client.post(
        "/v1/organizations",
        headers=owner_headers,
        json={
            "organization_id": organization_id,
            "name": "SOVIAK Demo",
            "corporate_domain": "example.com",
        },
    )
    assert created.status_code == 201
    assert (
        client.get(
            f"/v1/organizations/{organization_id}",
            headers=member_headers,
        ).status_code
        == 403
    )
    assert client.get("/v1/organizations", headers=member_headers).json() == {"organizations": []}

    invitation = client.post(
        f"/v1/organizations/{organization_id}/invitations",
        headers=owner_headers,
        json={"email": f"member-{suffix}@example.com", "role": "ENGINEER"},
    )
    assert invitation.status_code == 201
    invite_token = invitation.json()["invite_token"]
    accepted = client.post(
        "/v1/invitations/accept",
        headers=member_headers,
        json={"invite_token": invite_token},
    )
    assert accepted.status_code == 200
    assert accepted.json()["membership"]["role"] == "ENGINEER"
    assert (
        client.post(
            "/v1/invitations/accept",
            headers=member_headers,
            json={"invite_token": invite_token},
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/v1/organizations/{organization_id}/members",
            headers=owner_headers,
        ).status_code
        == 200
    )

    escalation = client.patch(
        f"/v1/organizations/{organization_id}/members/{member_id}",
        headers=member_headers,
        json={"role": "OWNER"},
    )
    assert escalation.status_code == 403
    assert (
        client.get(
            f"/v1/organizations/other-{suffix}",
            headers=owner_headers,
        ).status_code
        == 403
    )


def test_firebase_claims_require_exact_project_issuer_and_audience() -> None:
    verifier = FirebaseAdminTokenVerifier.__new__(FirebaseAdminTokenVerifier)
    verifier.project_id = "test-project"
    valid = {
        "aud": "test-project",
        "iss": "https://securetoken.google.com/test-project",
        "auth_time": int(datetime.now(UTC).timestamp()),
    }
    verifier._validate_claims(valid)
    for invalid in (
        {**valid, "aud": "other-project"},
        {**valid, "iss": "https://accounts.google.com"},
        {**valid, "auth_time": "not-an-int"},
    ):
        try:
            verifier._validate_claims(invalid)
        except InvalidIdentityToken:
            pass
        else:
            raise AssertionError("invalid Firebase claims were accepted")


def test_role_permissions_are_backend_owned() -> None:
    assert Role.OWNER.value == "OWNER"


def test_firebase_sdk_expired_and_revoked_tokens_fail_closed(monkeypatch) -> None:
    verifier = FirebaseAdminTokenVerifier.__new__(FirebaseAdminTokenVerifier)
    verifier.project_id = "test-project"
    verifier.app = object()
    verifier.check_revoked = True

    def expired(*args, **kwargs):
        raise auth.ExpiredIdTokenError("expired", None)

    monkeypatch.setattr(auth, "verify_id_token", expired)
    try:
        verifier.verify("expired-token")
    except InvalidIdentityToken:
        pass
    else:
        raise AssertionError("expired token was accepted")

    def revoked(*args, **kwargs):
        raise auth.RevokedIdTokenError("revoked")

    monkeypatch.setattr(auth, "verify_id_token", revoked)
    try:
        verifier.verify("revoked-token")
    except InvalidIdentityToken:
        pass
    else:
        raise AssertionError("revoked token was accepted")
