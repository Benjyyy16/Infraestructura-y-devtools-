from __future__ import annotations

from typing import Any, Protocol

import firebase_admin
from firebase_admin import auth

from ..domain.identity import Principal


class AuthenticationNotConfigured(RuntimeError):
    pass


class InvalidIdentityToken(RuntimeError):
    pass


class TokenVerifier(Protocol):
    def verify(self, id_token: str) -> Principal: ...

    def revoke_refresh_tokens(self, user_id: str) -> None: ...


class FirebaseAdminTokenVerifier:
    """Verifies Identity Platform/Firebase ID tokens through the official SDK."""

    def __init__(self, project_id: str | None, check_revoked: bool = True) -> None:
        if not project_id:
            raise AuthenticationNotConfigured("SOVIAK_FIREBASE_PROJECT_ID is required")
        self.project_id = project_id
        self.check_revoked = check_revoked
        try:
            self.app = firebase_admin.get_app()
        except ValueError:
            self.app = firebase_admin.initialize_app(options={"projectId": project_id})

    def verify(self, id_token: str) -> Principal:
        if not id_token or len(id_token) > 16_384:
            raise InvalidIdentityToken("invalid identity token")
        try:
            claims = auth.verify_id_token(
                id_token,
                app=self.app,
                check_revoked=self.check_revoked,
            )
        except Exception as exc:
            raise InvalidIdentityToken("identity token rejected") from exc
        self._validate_claims(claims)
        user_id = claims.get("uid") or claims.get("sub")
        if not isinstance(user_id, str) or not user_id:
            raise InvalidIdentityToken("identity token has no stable subject")
        return Principal(
            user_id=user_id,
            email=claims.get("email"),
            display_name=claims.get("name"),
            issuer=claims["iss"],
            audience=claims["aud"],
            auth_time=int(claims["auth_time"]),
        )

    def revoke_refresh_tokens(self, user_id: str) -> None:
        try:
            auth.revoke_refresh_tokens(user_id, app=self.app)
        except Exception as exc:
            raise InvalidIdentityToken("remote session revocation failed") from exc

    def _validate_claims(self, claims: dict[str, Any]) -> None:
        expected_issuer = f"https://securetoken.google.com/{self.project_id}"
        if claims.get("aud") != self.project_id or claims.get("iss") != expected_issuer:
            raise InvalidIdentityToken("identity token issuer or audience rejected")
        if not isinstance(claims.get("auth_time"), int):
            raise InvalidIdentityToken("identity token auth_time rejected")


class StaticTokenVerifier:
    """Test-only verifier. It is never selected by production configuration."""

    def __init__(self, tokens: dict[str, Principal]) -> None:
        self.tokens = tokens
        self.revoked: list[str] = []

    def verify(self, id_token: str) -> Principal:
        principal = self.tokens.get(id_token)
        if principal is None:
            raise InvalidIdentityToken("identity token rejected")
        return principal

    def revoke_refresh_tokens(self, user_id: str) -> None:
        self.revoked.append(user_id)


class UnconfiguredTokenVerifier:
    def verify(self, id_token: str) -> Principal:
        raise AuthenticationNotConfigured("Firebase authentication is not configured")

    def revoke_refresh_tokens(self, user_id: str) -> None:
        raise AuthenticationNotConfigured("Firebase authentication is not configured")


class LazyFirebaseTokenVerifier:
    """Avoids credential lookup during API import and health checks."""

    def __init__(self, project_id: str, check_revoked: bool) -> None:
        self.project_id = project_id
        self.check_revoked = check_revoked
        self._delegate: FirebaseAdminTokenVerifier | None = None

    def _get(self) -> FirebaseAdminTokenVerifier:
        if self._delegate is None:
            self._delegate = FirebaseAdminTokenVerifier(self.project_id, self.check_revoked)
        return self._delegate

    def verify(self, id_token: str) -> Principal:
        return self._get().verify(id_token)

    def revoke_refresh_tokens(self, user_id: str) -> None:
        self._get().revoke_refresh_tokens(user_id)
