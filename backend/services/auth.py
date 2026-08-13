"""Authentication business rules.

No FastAPI imports: this module decides *what* is allowed, and the router
decides how to say it over HTTP. Every failure here is a domain exception.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

from backend.core.config import Settings
from backend.core.exceptions import AppError, ConflictError, NotFoundError
from backend.core.security import (
    TokenError,
    create_token,
    decode_token,
    hash_password,
    needs_rehash,
    verify_password,
)
from backend.models.refresh_token import RefreshToken
from backend.models.user import User, UserRole
from backend.repositories.refresh_token import RefreshTokenRepository
from backend.repositories.user import UserRepository
from backend.schemas.auth import LoginResponse, TokenPair
from backend.schemas.user import UserCreate, UserRead

logger = logging.getLogger(__name__)


class AuthenticationError(AppError):
    """Credentials were rejected, or a token is unusable."""

    code = "authentication_failed"
    status_code = 401


class InactiveUserError(AppError):
    """The account exists but has been deactivated."""

    code = "account_inactive"
    status_code = 403


class AuthService:
    """Login, token refresh, logout and account management."""

    def __init__(
        self,
        *,
        users: UserRepository,
        refresh_tokens: RefreshTokenRepository,
        settings: Settings,
    ) -> None:
        self._users = users
        self._refresh_tokens = refresh_tokens
        self._settings = settings

    # --- Registration ----------------------------------------------------

    async def create_user(self, payload: UserCreate) -> User:
        """Create a staff account.

        Raises:
            ConflictError: If the email is already registered.
        """
        if await self._users.email_exists(payload.email):
            msg = f"An account already exists for {payload.email}"
            raise ConflictError(msg, details={"email": payload.email})

        user = User(
            email=payload.email,
            full_name=payload.full_name,
            hashed_password=hash_password(payload.password),
            role=payload.role,
            is_active=True,
        )
        await self._users.add(user)
        logger.info("Created user", extra={"user_id": str(user.id), "role": user.role.value})
        return user

    # --- Login -----------------------------------------------------------

    async def login(self, email: str, password: str) -> LoginResponse:
        """Verify credentials and issue a token pair.

        Raises:
            AuthenticationError: If the email is unknown or the password wrong.
            InactiveUserError: If the account has been deactivated.
        """
        user = await self._users.get_by_email(email)

        # Same generic message whether the email is unknown or the password is
        # wrong: distinguishing them tells an attacker which addresses exist.
        if user is None or not verify_password(password, user.hashed_password):
            logger.info("Failed login attempt", extra={"email": email})
            msg = "Incorrect email or password"
            raise AuthenticationError(msg)

        if not user.is_active:
            logger.info("Login blocked for inactive account", extra={"user_id": str(user.id)})
            msg = "This account has been deactivated"
            raise InactiveUserError(msg)

        # Transparently upgrade the hash when the cost parameters have moved on.
        if needs_rehash(user.hashed_password):
            user.hashed_password = hash_password(password)
            logger.info("Rehashed password", extra={"user_id": str(user.id)})

        user.last_login_at = datetime.now(UTC)
        tokens = await self._issue_tokens(user)
        logger.info("Login succeeded", extra={"user_id": str(user.id)})

        return LoginResponse(
            **tokens.model_dump(),
            user=UserRead.model_validate(user),
        )

    async def _issue_tokens(self, user: User) -> TokenPair:
        """Mint an access/refresh pair and record the refresh token."""
        access_token, _, access_expires = create_token(
            subject=str(user.id),
            token_type="access",
            settings=self._settings,
            extra_claims={"role": user.role.value, "email": user.email},
        )
        refresh_token, refresh_jti, refresh_expires = create_token(
            subject=str(user.id),
            token_type="refresh",
            settings=self._settings,
        )

        await self._refresh_tokens.add(
            RefreshToken(jti=refresh_jti, user_id=user.id, expires_at=refresh_expires)
        )

        expires_in = int((access_expires - datetime.now(UTC)).total_seconds())
        return TokenPair(
            access_token=access_token,
            refresh_token=refresh_token,
            expires_in=max(expires_in, 0),
        )

    # --- Refresh ---------------------------------------------------------

    async def refresh(self, refresh_token: str) -> TokenPair:
        """Exchange a refresh token for a new pair, rotating the old one.

        Rotation means a stolen refresh token is usable at most once, and the
        theft is visible: the legitimate holder's next refresh fails.

        Raises:
            AuthenticationError: If the token is invalid, expired, unknown or
                already revoked.
            InactiveUserError: If the account has since been deactivated.
        """
        try:
            claims = decode_token(refresh_token, expected_type="refresh", settings=self._settings)
        except TokenError as exc:
            raise AuthenticationError(str(exc)) from exc

        now = datetime.now(UTC)
        record = await self._refresh_tokens.get_by_jti(claims["jti"])

        if record is None:
            # Correctly signed but never issued by us, or already cleaned up.
            msg = "Refresh token is not recognised"
            raise AuthenticationError(msg)

        if not record.is_usable(now=now):
            # Reuse of a rotated token is the signature of a stolen credential,
            # so every session for the user is ended rather than just this one.
            await self._refresh_tokens.revoke_all_for_user(record.user_id, now=now)
            logger.warning(
                "Revoked all sessions after reuse of a spent refresh token",
                extra={"user_id": str(record.user_id)},
            )
            msg = "Refresh token has already been used or revoked"
            raise AuthenticationError(msg)

        user = await self._users.get(record.user_id)
        if user is None:
            msg = "Account no longer exists"
            raise AuthenticationError(msg)
        if not user.is_active:
            msg = "This account has been deactivated"
            raise InactiveUserError(msg)

        await self._refresh_tokens.revoke(record, now=now)
        return await self._issue_tokens(user)

    # --- Logout ----------------------------------------------------------

    async def logout(self, refresh_token: str) -> None:
        """Revoke a refresh token.

        Deliberately silent about unknown tokens: logout is idempotent, and a
        client retrying after a dropped connection should not see an error.
        """
        try:
            claims = decode_token(refresh_token, expected_type="refresh", settings=self._settings)
        except TokenError:
            return

        record = await self._refresh_tokens.get_by_jti(claims["jti"])
        if record is not None and record.revoked_at is None:
            await self._refresh_tokens.revoke(record, now=datetime.now(UTC))
            logger.info("Logged out", extra={"user_id": str(record.user_id)})

    # --- Current user ----------------------------------------------------

    async def user_from_access_token(self, token: str) -> User:
        """Resolve the user an access token identifies.

        The user is loaded rather than trusted from the token's claims: a role
        changed or an account deactivated mid-session must take effect on the
        next request, not when the token happens to expire.

        Raises:
            AuthenticationError: If the token is invalid or the user is gone.
            InactiveUserError: If the account has been deactivated.
        """
        try:
            claims = decode_token(token, expected_type="access", settings=self._settings)
        except TokenError as exc:
            raise AuthenticationError(str(exc)) from exc

        try:
            user_id = uuid.UUID(claims["sub"])
        except (ValueError, TypeError) as exc:
            msg = "Token subject is not a valid user ID"
            raise AuthenticationError(msg) from exc

        user = await self._users.get(user_id)
        if user is None:
            msg = "Account no longer exists"
            raise AuthenticationError(msg)
        if not user.is_active:
            msg = "This account has been deactivated"
            raise InactiveUserError(msg)
        return user

    # --- Account management ----------------------------------------------

    async def change_password(self, user: User, current: str, new: str) -> None:
        """Change a user's own password and end their other sessions.

        Raises:
            AuthenticationError: If ``current`` does not match.
        """
        if not verify_password(current, user.hashed_password):
            msg = "Current password is incorrect"
            raise AuthenticationError(msg)

        user.hashed_password = hash_password(new)
        # A password change is how someone responds to a suspected compromise;
        # leaving other sessions alive would defeat it.
        revoked = await self._refresh_tokens.revoke_all_for_user(user.id, now=datetime.now(UTC))
        logger.info(
            "Password changed", extra={"user_id": str(user.id), "sessions_revoked": revoked}
        )

    async def set_active(self, user_id: uuid.UUID, *, active: bool) -> User:
        """Activate or deactivate an account.

        Raises:
            NotFoundError: If no such user exists.
        """
        user = await self._users.get(user_id)
        if user is None:
            msg = f"User {user_id} does not exist"
            raise NotFoundError(msg)

        user.is_active = active
        if not active:
            await self._refresh_tokens.revoke_all_for_user(user.id, now=datetime.now(UTC))
        logger.info("Set account active=%s", active, extra={"user_id": str(user_id)})
        return user

    async def list_users(
        self, *, role: UserRole | None = None, limit: int = 50, offset: int = 0
    ) -> tuple[list[User], int]:
        """Return one page of users, optionally filtered by role."""
        if role is not None:
            return await self._users.list_by_role(role, limit=limit, offset=offset)
        return await self._users.list(limit=limit, offset=offset)
