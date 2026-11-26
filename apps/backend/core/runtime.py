"""Per-launch session held in memory only. Until the launcher configures it, every request is refused."""

import hmac
import secrets
from dataclasses import dataclass, field

TOKEN_BYTES = 32
MIN_TOKEN_LENGTH = 43  # URL-safe text length of 32 random bytes


def new_token() -> str:
    return secrets.token_urlsafe(TOKEN_BYTES)


@dataclass(frozen=True)
class Session:
    port: int
    # Excluded from repr so that it cannot reach logs or tracebacks through the object.
    token: str = field(repr=False)

    def __post_init__(self) -> None:
        if not 0 < self.port < 65536:
            raise ValueError("port out of range")
        if len(self.token) < MIN_TOKEN_LENGTH:
            raise ValueError("session token too short")

    @property
    def authority(self) -> str:
        return f"127.0.0.1:{self.port}"

    @property
    def origin(self) -> str:
        return f"http://{self.authority}"

    def matches(self, authorization: str) -> bool:
        scheme, _, supplied = authorization.partition(" ")
        if scheme != "Bearer" or not supplied:
            return False
        # WSGI header values are latin-1; compare bytes in constant time.
        return hmac.compare_digest(supplied.encode("latin-1", "replace"), self.token.encode("ascii"))


_current: Session | None = None


def configure(session: Session | None) -> None:
    global _current
    _current = session


def current() -> Session | None:
    return _current
