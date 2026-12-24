"""Passwords and tokens."""

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from threading import BoundedSemaphore
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

ACCESS_TOKEN_LIFETIME = timedelta(minutes=15)  # contract §6.10
MIN_PASSWORD_LENGTH = 8

# Argon2id with OWASP's settings: 19 MB for each password. A few at a time, so that many sign-ins at once
# cannot use up the memory of a small server.
_hasher = PasswordHasher(time_cost=2, memory_cost=19_456, parallelism=1)
_turns = BoundedSemaphore(4)


def hash_password(password: str) -> str:
    with _turns:
        return _hasher.hash(password)


_NO_ACCOUNT = hash_password(secrets.token_hex(16))


def password_matches(password: str, password_hash: str | None) -> bool:
    """With no hash it takes the same time and says no, so the time does not reveal which accounts exist."""
    with _turns:
        try:
            return _hasher.verify(password_hash or _NO_ACCOUNT, password) and password_hash is not None
        except VerificationError, InvalidHashError:
            return False


def temporary_password() -> str:
    """Contract §6.9: 10 letters and digits that are not easily confused."""
    return "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789") for _ in range(10))


def new_refresh_token() -> str:
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    # Plain SHA-256 is enough for a long random value; slow hashing is for passwords.
    return hashlib.sha256(token.encode()).hexdigest()


def keyed_hash(value: str, key: str) -> str:
    return hmac.new(key.encode(), value.encode(), hashlib.sha256).hexdigest()


@dataclass(frozen=True)
class AccessToken:
    user_id: UUID
    session_id: UUID


class TokenExpired(Exception):
    pass


class TokenInvalid(Exception):
    pass


def make_access_token(user_id: UUID, session_id: UUID, key: str) -> str:
    now = datetime.now(UTC)
    claims = {"sub": str(user_id), "sid": str(session_id), "iat": now, "exp": now + ACCESS_TOKEN_LIFETIME}
    return jwt.encode(claims, key, algorithm="HS256")


def read_access_token(token: str, key: str) -> AccessToken:
    try:
        claims = jwt.decode(token, key, algorithms=["HS256"], options={"require": ["exp", "sub", "sid"]})
        return AccessToken(UUID(claims["sub"]), UUID(claims["sid"]))
    except jwt.ExpiredSignatureError as e:
        raise TokenExpired from e
    except (jwt.InvalidTokenError, ValueError, AttributeError, TypeError) as e:
        raise TokenInvalid from e
