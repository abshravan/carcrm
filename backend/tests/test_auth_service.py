"""Tests for the authentication business rules.

These call the service directly — no HTTP — which is the payoff of keeping
FastAPI out of the service layer.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import Settings
from backend.core.exceptions import ConflictError, NotFoundError
from backend.core.security import create_token, decode_token, verify_password
from backend.models.refresh_token import RefreshToken
from backend.models.user import UserRole
from backend.repositories.refresh_token import RefreshTokenRepository
from backend.repositories.user import UserRepository
from backend.schemas.user import UserCreate
from backend.services.auth import AuthenticationError, AuthService, InactiveUserError
from backend.tests.conftest import TEST_PASSWORD, MakeUser


@pytest.fixture
def service(sqlite_session: AsyncSession, settings: Settings) -> AuthService:
    """Return an auth service backed by the in-memory database."""
    return AuthService(
        users=UserRepository(sqlite_session),
        refresh_tokens=RefreshTokenRepository(sqlite_session),
        settings=settings,
    )


class TestCreateUser:
    async def test_creates_a_user_with_a_hashed_password(self, service: AuthService) -> None:
        user = await service.create_user(
            UserCreate(
                email="owner@workshop.example",
                full_name="Owner",
                password="a-long-enough-password",
                role=UserRole.OWNER,
            )
        )

        assert user.email == "owner@workshop.example"
        assert user.hashed_password != "a-long-enough-password"
        assert verify_password("a-long-enough-password", user.hashed_password)
        assert user.is_active is True

    async def test_duplicate_email_is_rejected(self, service: AuthService) -> None:
        payload = UserCreate(
            email="dup@workshop.example",
            full_name="First",
            password="a-long-enough-password",
            role=UserRole.RECEPTION,
        )
        await service.create_user(payload)

        with pytest.raises(ConflictError, match="already exists"):
            await service.create_user(payload)

    async def test_duplicate_email_differing_only_in_case_is_rejected(
        self, service: AuthService
    ) -> None:
        """Emails are matched case-insensitively, so this must conflict."""
        await service.create_user(
            UserCreate(
                email="Case@Workshop.example",
                full_name="First",
                password="a-long-enough-password",
                role=UserRole.RECEPTION,
            )
        )

        with pytest.raises(ConflictError):
            await service.create_user(
                UserCreate(
                    email="CASE@workshop.EXAMPLE",
                    full_name="Second",
                    password="a-long-enough-password",
                    role=UserRole.RECEPTION,
                )
            )


class TestLogin:
    async def test_valid_credentials_return_tokens_and_the_user(
        self, service: AuthService, make_user: MakeUser, settings: Settings
    ) -> None:
        user = await make_user(email="rec@workshop.example", role=UserRole.RECEPTION)

        result = await service.login("rec@workshop.example", TEST_PASSWORD)

        assert result.user.id == user.id
        assert result.token_type == "bearer"
        assert result.expires_in > 0
        claims = decode_token(result.access_token, expected_type="access", settings=settings)
        assert claims["sub"] == str(user.id)
        assert claims["role"] == "reception"

    async def test_login_is_case_insensitive_on_email(
        self, service: AuthService, make_user: MakeUser
    ) -> None:
        await make_user(email="mixed@workshop.example")
        result = await service.login("MIXED@Workshop.EXAMPLE", TEST_PASSWORD)
        assert result.user.email == "mixed@workshop.example"

    async def test_login_records_the_time(self, service: AuthService, make_user: MakeUser) -> None:
        user = await make_user(email="stamp@workshop.example")
        assert user.last_login_at is None

        await service.login("stamp@workshop.example", TEST_PASSWORD)

        assert user.last_login_at is not None

    async def test_wrong_password_is_rejected(
        self, service: AuthService, make_user: MakeUser
    ) -> None:
        await make_user(email="rec@workshop.example")

        with pytest.raises(AuthenticationError, match="Incorrect email or password"):
            await service.login("rec@workshop.example", "not-the-password")

    async def test_unknown_email_gives_the_same_message_as_a_wrong_password(
        self, service: AuthService, make_user: MakeUser
    ) -> None:
        """User enumeration: the two failures must be indistinguishable."""
        await make_user(email="known@workshop.example")

        with pytest.raises(AuthenticationError) as unknown:
            await service.login("nobody@workshop.example", TEST_PASSWORD)
        with pytest.raises(AuthenticationError) as wrong:
            await service.login("known@workshop.example", "wrong-password")

        assert str(unknown.value) == str(wrong.value)

    async def test_inactive_account_cannot_sign_in(
        self, service: AuthService, make_user: MakeUser
    ) -> None:
        await make_user(email="gone@workshop.example", is_active=False)

        with pytest.raises(InactiveUserError, match="deactivated"):
            await service.login("gone@workshop.example", TEST_PASSWORD)

    async def test_empty_password_is_rejected(
        self, service: AuthService, make_user: MakeUser
    ) -> None:
        await make_user(email="rec@workshop.example")

        with pytest.raises(AuthenticationError):
            await service.login("rec@workshop.example", "")


class TestRefresh:
    async def test_refresh_returns_a_new_pair(
        self, service: AuthService, make_user: MakeUser
    ) -> None:
        await make_user(email="rec@workshop.example")
        first = await service.login("rec@workshop.example", TEST_PASSWORD)

        second = await service.refresh(first.refresh_token)

        assert second.access_token != first.access_token
        assert second.refresh_token != first.refresh_token

    async def test_used_refresh_token_cannot_be_replayed(
        self, service: AuthService, make_user: MakeUser
    ) -> None:
        """Rotation: the presented token is spent by the exchange."""
        await make_user(email="rec@workshop.example")
        login = await service.login("rec@workshop.example", TEST_PASSWORD)
        await service.refresh(login.refresh_token)

        with pytest.raises(AuthenticationError, match="already been used"):
            await service.refresh(login.refresh_token)

    async def test_replaying_a_spent_token_revokes_every_session(
        self, service: AuthService, make_user: MakeUser
    ) -> None:
        """Replay signals theft, so the thief and the victim are both logged out."""
        await make_user(email="rec@workshop.example")
        login = await service.login("rec@workshop.example", TEST_PASSWORD)
        rotated = await service.refresh(login.refresh_token)

        with pytest.raises(AuthenticationError):
            await service.refresh(login.refresh_token)

        # The legitimate holder's newest token is dead too.
        with pytest.raises(AuthenticationError):
            await service.refresh(rotated.refresh_token)

    async def test_access_token_is_not_accepted_as_a_refresh_token(
        self, service: AuthService, make_user: MakeUser
    ) -> None:
        await make_user(email="rec@workshop.example")
        login = await service.login("rec@workshop.example", TEST_PASSWORD)

        with pytest.raises(AuthenticationError, match="Expected a refresh token"):
            await service.refresh(login.access_token)

    async def test_expired_refresh_token_is_rejected(
        self, service: AuthService, settings: Settings, make_user: MakeUser
    ) -> None:
        user = await make_user(email="rec@workshop.example")
        token, jti, expires_at = create_token(
            subject=str(user.id),
            token_type="refresh",
            settings=settings,
            expires_delta=timedelta(seconds=-1),
        )
        await RefreshTokenRepository(service._refresh_tokens._session).add(  # noqa: SLF001
            RefreshToken(jti=jti, user_id=user.id, expires_at=expires_at)
        )

        with pytest.raises(AuthenticationError):
            await service.refresh(token)

    async def test_well_formed_but_unissued_token_is_rejected(
        self, service: AuthService, settings: Settings, make_user: MakeUser
    ) -> None:
        """Correctly signed but with no matching record — never issued by us."""
        user = await make_user(email="rec@workshop.example")
        token, _, _ = create_token(subject=str(user.id), token_type="refresh", settings=settings)

        with pytest.raises(AuthenticationError, match="not recognised"):
            await service.refresh(token)

    async def test_deactivated_user_cannot_refresh(
        self, service: AuthService, make_user: MakeUser
    ) -> None:
        """A revoked employee's session must not survive on an existing token."""
        user = await make_user(email="rec@workshop.example")
        login = await service.login("rec@workshop.example", TEST_PASSWORD)
        user.is_active = False

        with pytest.raises(InactiveUserError):
            await service.refresh(login.refresh_token)


class TestLogout:
    async def test_logout_revokes_the_token(
        self, service: AuthService, make_user: MakeUser
    ) -> None:
        await make_user(email="rec@workshop.example")
        login = await service.login("rec@workshop.example", TEST_PASSWORD)

        await service.logout(login.refresh_token)

        with pytest.raises(AuthenticationError):
            await service.refresh(login.refresh_token)

    async def test_logout_is_idempotent(self, service: AuthService, make_user: MakeUser) -> None:
        await make_user(email="rec@workshop.example")
        login = await service.login("rec@workshop.example", TEST_PASSWORD)

        await service.logout(login.refresh_token)
        await service.logout(login.refresh_token)  # must not raise

    async def test_logout_ignores_garbage(self, service: AuthService) -> None:
        await service.logout("not-a-token")  # must not raise


class TestCurrentUser:
    async def test_access_token_resolves_to_the_user(
        self, service: AuthService, make_user: MakeUser
    ) -> None:
        created = await make_user(email="rec@workshop.example")
        login = await service.login("rec@workshop.example", TEST_PASSWORD)

        resolved = await service.user_from_access_token(login.access_token)

        assert resolved.id == created.id

    async def test_role_change_takes_effect_immediately(
        self, service: AuthService, make_user: MakeUser
    ) -> None:
        """The user is loaded from the database, not trusted from the claims."""
        user = await make_user(email="rec@workshop.example", role=UserRole.RECEPTION)
        login = await service.login("rec@workshop.example", TEST_PASSWORD)
        user.role = UserRole.OWNER

        resolved = await service.user_from_access_token(login.access_token)

        assert resolved.role is UserRole.OWNER

    async def test_deactivation_takes_effect_before_the_token_expires(
        self, service: AuthService, make_user: MakeUser
    ) -> None:
        user = await make_user(email="rec@workshop.example")
        login = await service.login("rec@workshop.example", TEST_PASSWORD)
        user.is_active = False

        with pytest.raises(InactiveUserError):
            await service.user_from_access_token(login.access_token)

    async def test_token_for_a_deleted_user_is_rejected(
        self, service: AuthService, settings: Settings
    ) -> None:
        token, _, _ = create_token(
            subject=str(uuid.uuid4()), token_type="access", settings=settings
        )

        with pytest.raises(AuthenticationError, match="no longer exists"):
            await service.user_from_access_token(token)

    async def test_token_with_a_non_uuid_subject_is_rejected(
        self, service: AuthService, settings: Settings
    ) -> None:
        token, _, _ = create_token(subject="not-a-uuid", token_type="access", settings=settings)

        with pytest.raises(AuthenticationError, match="not a valid user ID"):
            await service.user_from_access_token(token)


class TestPasswordChange:
    async def test_password_is_changed(self, service: AuthService, make_user: MakeUser) -> None:
        user = await make_user(email="rec@workshop.example")

        await service.change_password(user, TEST_PASSWORD, "a-brand-new-password")

        assert verify_password("a-brand-new-password", user.hashed_password)

    async def test_wrong_current_password_is_rejected(
        self, service: AuthService, make_user: MakeUser
    ) -> None:
        user = await make_user(email="rec@workshop.example")
        original = user.hashed_password

        with pytest.raises(AuthenticationError, match="Current password is incorrect"):
            await service.change_password(user, "wrong-password", "a-brand-new-password")

        assert user.hashed_password == original

    async def test_changing_the_password_ends_other_sessions(
        self, service: AuthService, make_user: MakeUser
    ) -> None:
        user = await make_user(email="rec@workshop.example")
        login = await service.login("rec@workshop.example", TEST_PASSWORD)

        await service.change_password(user, TEST_PASSWORD, "a-brand-new-password")

        with pytest.raises(AuthenticationError):
            await service.refresh(login.refresh_token)


class TestAccountAdministration:
    async def test_deactivation_revokes_live_sessions(
        self, service: AuthService, make_user: MakeUser
    ) -> None:
        user = await make_user(email="tech@workshop.example", role=UserRole.TECHNICIAN)
        login = await service.login("tech@workshop.example", TEST_PASSWORD)

        await service.set_active(user.id, active=False)

        assert user.is_active is False
        with pytest.raises((AuthenticationError, InactiveUserError)):
            await service.refresh(login.refresh_token)

    async def test_reactivation_restores_sign_in(
        self, service: AuthService, make_user: MakeUser
    ) -> None:
        user = await make_user(email="tech@workshop.example", is_active=False)

        await service.set_active(user.id, active=True)

        result = await service.login("tech@workshop.example", TEST_PASSWORD)
        assert result.user.is_active is True

    async def test_unknown_user_raises_not_found(self, service: AuthService) -> None:
        with pytest.raises(NotFoundError):
            await service.set_active(uuid.uuid4(), active=False)

    async def test_list_users_filters_by_role(
        self, service: AuthService, make_user: MakeUser
    ) -> None:
        await make_user(email="t1@workshop.example", role=UserRole.TECHNICIAN)
        await make_user(email="t2@workshop.example", role=UserRole.TECHNICIAN)
        await make_user(email="o1@workshop.example", role=UserRole.OWNER)

        technicians, total = await service.list_users(role=UserRole.TECHNICIAN)

        assert total == 2
        assert {user.email for user in technicians} == {
            "t1@workshop.example",
            "t2@workshop.example",
        }

    async def test_list_users_without_a_filter_returns_everyone(
        self, service: AuthService, make_user: MakeUser
    ) -> None:
        await make_user(email="t1@workshop.example", role=UserRole.TECHNICIAN)
        await make_user(email="o1@workshop.example", role=UserRole.OWNER)

        _, total = await service.list_users()

        assert total == 2


class TestTokenHousekeeping:
    async def test_expired_tokens_are_purged(
        self, sqlite_session: AsyncSession, make_user: MakeUser
    ) -> None:
        user = await make_user(email="rec@workshop.example")
        repo = RefreshTokenRepository(sqlite_session)
        now = datetime.now(UTC)
        await repo.add(RefreshToken(jti="old", user_id=user.id, expires_at=now - timedelta(days=1)))
        await repo.add(
            RefreshToken(jti="live", user_id=user.id, expires_at=now + timedelta(days=1))
        )

        deleted = await repo.delete_expired(now=now)

        assert deleted == 1
        assert await repo.get_by_jti("live") is not None
        assert await repo.get_by_jti("old") is None
