"""Account creation: self-service sign-up and the environment admin.

Who becomes admin:

- When ``SELFREPAIR_BOOTSTRAP_EMAIL`` / ``SELFREPAIR_BOOTSTRAP_PASSWORD`` name
  an admin, that account is the admin and every sign-up is a viewer.
- Otherwise the first account created on an empty server is the admin and
  later sign-ups are viewers.

Sign-up emails are not verified, so an account never becomes admin just because
its email matches the configured one: the environment password is set with it.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass

from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from selfrepair.auth.passwords import hash_password
from selfrepair.persistence.auth_models import UserCredential
from selfrepair.persistence.models import Org, User, UserRole
from selfrepair.runtime_mode import is_dev_mode

logger = logging.getLogger(__name__)

MIN_PASSWORD_LENGTH = 8
DEFAULT_ORG_NAME = "local"
# Serialises account creation, so two simultaneous first sign-ups (or two API
# replicas starting up) can't both create an admin.
_ACCOUNTS_LOCK_ID = 0x5E1F4EA1


class EmailTakenError(Exception):
    """An account with this email already exists."""


@dataclass(frozen=True)
class EnvAdmin:
    email: str
    password: str


def signup_enabled() -> bool:
    """``SELFREPAIR_ALLOW_SIGNUP`` when set, else on in development only.

    Production stays closed unless opted in: on a public server a stranger
    could otherwise create the first account and become admin.
    """
    raw = os.getenv("SELFREPAIR_ALLOW_SIGNUP", "").strip().lower()
    if raw:
        return raw in {"1", "true", "yes", "on"}
    return is_dev_mode()


def _bootstrap_email() -> str:
    return os.getenv("SELFREPAIR_BOOTSTRAP_EMAIL", "").strip()


def org_name() -> str:
    return os.getenv("SELFREPAIR_BOOTSTRAP_ORG", "").strip() or DEFAULT_ORG_NAME


def env_admin() -> EnvAdmin | None:
    """The admin configured in the environment, or None if absent or invalid."""
    email = _bootstrap_email()
    if not email:
        return None
    password = os.getenv("SELFREPAIR_BOOTSTRAP_PASSWORD", "")
    if len(password) < MIN_PASSWORD_LENGTH:
        logger.warning(
            "SELFREPAIR_BOOTSTRAP_EMAIL is set but SELFREPAIR_BOOTSTRAP_PASSWORD "
            "is missing or shorter than %d characters; no admin was created",
            MIN_PASSWORD_LENGTH,
        )
        return None
    try:
        email = TypeAdapter(EmailStr).validate_python(email)
    except ValidationError:
        logger.warning(
            "SELFREPAIR_BOOTSTRAP_EMAIL is not a valid email; no admin was created"
        )
        return None
    return EnvAdmin(email=email, password=password)


def is_env_admin(user: User) -> bool:
    email = _bootstrap_email()
    return bool(email) and user.role == UserRole.ADMIN and user.email.lower() == email.lower()


async def lock_accounts(session: AsyncSession) -> None:
    if session.get_bind().dialect.name == "postgresql":
        await session.execute(
            text("SELECT pg_advisory_xact_lock(:id)"), {"id": _ACCOUNTS_LOCK_ID}
        )


async def _get_or_create_org(session: AsyncSession) -> Org:
    name = org_name()
    org = (
        await session.execute(select(Org).where(Org.name == name))
    ).scalar_one_or_none()
    if org is None:
        org = Org(name=name)
        session.add(org)
        await session.flush()
    return org


async def _add_user(
    session: AsyncSession, org: Org, email: str, password: str, role: UserRole
) -> User:
    user = User(org_id=org.id, email=email, role=role)
    session.add(user)
    await session.flush()
    session.add(UserCredential(user_id=user.id, password_hash=hash_password(password)))
    return user


async def _ensure_env_admin(session: AsyncSession) -> None:
    admin = env_admin()
    if admin is None:
        return
    org = await _get_or_create_org(session)
    user = (
        await session.execute(
            select(User).where(
                User.org_id == org.id,
                func.lower(User.email) == admin.email.lower(),
            )
        )
    ).scalar_one_or_none()
    if user is None:
        await _add_user(session, org, admin.email, admin.password, UserRole.ADMIN)
        logger.info("created the admin account from SELFREPAIR_BOOTSTRAP_EMAIL")
        return
    cred = await session.get(UserCredential, user.id)
    if user.role == UserRole.ADMIN and cred is not None:
        # Already set up. Keep its password: it may have been rotated since.
        return
    # Someone may have signed up with this email before it was configured, so
    # take the account over with the configured password, not just the role.
    user.role = UserRole.ADMIN
    user.disabled_at = None
    if cred is None:
        session.add(
            UserCredential(
                user_id=user.id, password_hash=hash_password(admin.password)
            )
        )
    else:
        cred.password_hash = hash_password(admin.password)
    logger.info("promoted the SELFREPAIR_BOOTSTRAP_EMAIL account to admin")


async def ensure_env_admin(session: AsyncSession) -> None:
    """Create the environment admin if one is configured and missing."""
    if env_admin() is None:
        return
    await lock_accounts(session)
    await _ensure_env_admin(session)
    await session.commit()


async def register_user(session: AsyncSession, email: str, password: str) -> User:
    """Create an account; see the module docstring for who becomes admin."""
    await lock_accounts(session)
    # Startup may have run before the database was up or migrated.
    await _ensure_env_admin(session)
    taken = (
        await session.execute(
            select(User.id).where(func.lower(User.email) == email.lower()).limit(1)
        )
    ).first()
    if taken is not None:
        await session.commit()
        raise EmailTakenError(email)
    accounts = (
        await session.execute(select(func.count()).select_from(UserCredential))
    ).scalar_one()
    # A configured but invalid admin fails closed: nobody is promoted.
    first = accounts == 0 and not _bootstrap_email()
    org = await _get_or_create_org(session)
    user = await _add_user(
        session, org, email, password, UserRole.ADMIN if first else UserRole.VIEWER
    )
    await session.commit()
    return user
