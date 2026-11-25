"""Passwords (bcrypt via passlib), JWTs (python-jose) and the in-memory login lockout."""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from jose import JWTError, jwt
from passlib.context import CryptContext

from .config import get_settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
# verified when the username does not exist, so a miss costs the same time as a hit
_DUMMY_HASH = pwd_context.hash("not-a-real-password-just-for-timing")


def verify_password(plain: str, hashed: str | None) -> bool:
    if not hashed:
        pwd_context.verify(plain, _DUMMY_HASH)
        return False
    try:
        return pwd_context.verify(plain, hashed)
    except (ValueError, TypeError):
        return False


@dataclass(frozen=True)
class TokenUser:
    user_id: int
    username: str
    role: str
    lawyer_id: int | None
    client_id: int | None


def create_access_token(user: TokenUser, expires_minutes: int | None = None) -> str:
    s = get_settings()
    now = datetime.now(timezone.utc)
    claims = {
        "sub": str(user.user_id), "username": user.username, "role": user.role,
        "lawyer_id": user.lawyer_id, "client_id": user.client_id,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=expires_minutes or s.jwt_expire_minutes)).timestamp()),
    }
    return jwt.encode(claims, s.jwt_secret.get_secret_value(), algorithm=s.jwt_algorithm)


def decode_access_token(token: str) -> TokenUser:
    """Raises ValueError for any invalid / expired / malformed token."""
    s = get_settings()
    try:
        c = jwt.decode(token, s.jwt_secret.get_secret_value(), algorithms=[s.jwt_algorithm],
                       options={"require_exp": True, "require_sub": True})
    except JWTError as exc:
        raise ValueError(str(exc)) from None
    role = c.get("role")
    if role not in ("admin", "lawyer", "client"):
        raise ValueError("bad role claim")
    return TokenUser(user_id=int(c["sub"]), username=str(c.get("username", "")), role=role,
                     lawyer_id=c.get("lawyer_id"), client_id=c.get("client_id"))


class LoginLockout:
    """N failures within the window lock the username for `lock_minutes`.

    Keyed by the submitted username (existing or not), so the lock itself does not reveal
    whether an account exists. In-memory: resets when the process restarts.
    """

    def __init__(self, max_failures: int, lock_minutes: int):
        self.max_failures = max_failures
        self.lock_seconds = lock_minutes * 60
        self._state: dict[str, tuple[int, float]] = {}     # key -> (failures, locked_until)
        self._lock = threading.Lock()

    @staticmethod
    def _key(username: str) -> str:
        return username.strip().lower()

    def locked_for(self, username: str) -> int:
        """Seconds the account is still locked (0 = not locked)."""
        with self._lock:
            failures, until = self._state.get(self._key(username), (0, 0.0))
            remaining = int(until - time.monotonic())
            if until and remaining <= 0:
                self._state.pop(self._key(username), None)
                return 0
            return max(remaining, 0)

    def record_failure(self, username: str) -> None:
        with self._lock:
            k = self._key(username)
            failures, until = self._state.get(k, (0, 0.0))
            failures += 1
            if failures >= self.max_failures:
                until = time.monotonic() + self.lock_seconds
            self._state[k] = (failures, until)

    def record_success(self, username: str) -> None:
        with self._lock:
            self._state.pop(self._key(username), None)

    def reset(self) -> None:
        with self._lock:
            self._state.clear()


_s = get_settings()
lockout = LoginLockout(_s.login_max_failures, _s.login_lock_minutes)


def hash_password(plain: str) -> str:
    """bcrypt (cost 12). Only this hash is ever sent to the database."""
    return pwd_context.hash(plain)


class RateLimiter:
    """At most `limit` events per key within `window_seconds` (in memory, per process)."""

    def __init__(self, limit: int, window_seconds: int):
        self.limit = limit
        self.window = window_seconds
        self._events: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str) -> int:
        """Records an event. Returns 0 if allowed, else seconds until the next slot frees up."""
        now = time.monotonic()
        with self._lock:
            recent = [t for t in self._events.get(key, []) if now - t < self.window]
            if len(recent) >= self.limit:
                self._events[key] = recent
                return int(self.window - (now - recent[0])) + 1
            recent.append(now)
            self._events[key] = recent
            return 0

    def reset(self) -> None:
        with self._lock:
            self._events.clear()


# public sign-up: 5 registrations per client IP per 10 minutes
register_limiter = RateLimiter(limit=5, window_seconds=600)
