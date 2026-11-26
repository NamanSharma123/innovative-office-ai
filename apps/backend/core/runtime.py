"""Per-launch credentials held in memory only. Until the launcher configures them, every request is refused."""

import hmac
import secrets
import time
from dataclasses import dataclass, field

TOKEN_BYTES = 32
MIN_TOKEN_LENGTH = 43  # URL-safe text length of 32 random bytes
MAX_SCRAPE_SECONDS = 3600


def new_token() -> str:
    return secrets.token_urlsafe(TOKEN_BYTES)


def _bearer_matches(authorization: str, token: str) -> bool:
    scheme, _, supplied = authorization.partition(" ")
    if scheme != "Bearer" or not supplied:
        return False
    # WSGI header values are latin-1; compare bytes in constant time.
    return hmac.compare_digest(supplied.encode("latin-1", "replace"), token.encode("ascii"))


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
        return _bearer_matches(authorization, self.token)


@dataclass(frozen=True)
class ScrapeCredential:
    """Short-lived credential for the engineering /metrics route. It never grants API access."""

    token: str = field(repr=False)
    expires_at: float  # time.monotonic() deadline

    def __post_init__(self) -> None:
        if len(self.token) < MIN_TOKEN_LENGTH:
            raise ValueError("scrape token too short")
        if self.expires_at - time.monotonic() > MAX_SCRAPE_SECONDS + 1:
            raise ValueError("scrape credential lifetime too long")

    def matches(self, authorization: str) -> bool:
        return time.monotonic() < self.expires_at and _bearer_matches(authorization, self.token)


_current: Session | None = None
_scrape: ScrapeCredential | None = None


def configure(session: Session | None, scrape: ScrapeCredential | None = None) -> None:
    global _current, _scrape
    _current, _scrape = session, scrape


def current() -> Session | None:
    return _current


def scrape_credential() -> ScrapeCredential | None:
    return _scrape
