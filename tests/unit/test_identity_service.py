from soviak.app.application.identity_service import AuthenticationError, IdentityService
from soviak.app.domain.identity import Principal, User
from soviak.app.infrastructure.audit import AuditRepository
from soviak.app.infrastructure.auth_provider import StaticTokenVerifier
from soviak.app.infrastructure.identity_store import InMemoryIdentityRepository


def _principal(user_id: str = "user-1") -> Principal:
    return Principal(
        user_id=user_id,
        email="user@example.com",
        display_name="User",
        issuer="https://securetoken.google.com/test-project",
        audience="test-project",
        auth_time=1,
    )


def test_authentication_uses_repository_contract() -> None:
    repository = InMemoryIdentityRepository()
    service = IdentityService(
        repository,
        StaticTokenVerifier({"token": _principal()}),
        AuditRepository(),
    )

    session = service.authenticate("token")

    assert repository.get_user("user-1") == session.user


def test_disabled_user_fails_closed() -> None:
    repository = InMemoryIdentityRepository()
    repository.save_user(User(user_id="user-1", email="user@example.com", disabled=True))
    service = IdentityService(
        repository,
        StaticTokenVerifier({"token": _principal()}),
        AuditRepository(),
    )

    try:
        service.authenticate("token")
    except AuthenticationError:
        pass
    else:
        raise AssertionError("disabled user was authenticated")
