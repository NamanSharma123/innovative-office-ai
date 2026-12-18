"""Per-launch credentials held in memory only. Until the launcher configures them, every request is refused."""

import hashlib
import hmac
import secrets
import threading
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
    # A new or ended launch never inherits an earlier launch's codes or cookie sessions.
    _GATE.clear()


def current() -> Session | None:
    return _current


def scrape_credential() -> ScrapeCredential | None:
    return _scrape


# ---- Bootstrap code and cookie session (ADR 0010 D1) ----------------------------------------------------------------
# Platforms whose web view cannot add a header to the page's own requests open `/launch?code=...` once. The code is
# random, valid for a few seconds, usable once, and only its digest is kept. Redeeming it creates a cookie session
# bound to the launch and to the client's User-Agent, lost when the launch ends. The cookie is HttpOnly, so no script
# can read it. JavaScript, URLs after the redirect, and logs never hold a credential.
BOOTSTRAP_SECONDS = 30
MAX_BOOTSTRAP_FAILURES = 5
MAX_COOKIE_SESSIONS = 4
COOKIE_NAME = "ioai_session"


def _digest(value: str) -> bytes:
    return hashlib.sha256(value.encode("utf-8", "replace")).digest()


class _Gate:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.clear()

    def clear(self) -> None:
        with self._lock:
            self._code: bytes | None = None
            self._code_expires = 0.0
            self._failures = 0
            self._sessions: list[tuple[bytes, bytes]] = []  # (cookie digest, client fingerprint)

    def issue(self) -> str:
        code = secrets.token_urlsafe(TOKEN_BYTES)
        with self._lock:
            self._code, self._code_expires, self._failures = _digest(code), time.monotonic() + BOOTSTRAP_SECONDS, 0
        return code

    def redeem(self, code: str, client: str) -> str | None:
        """The cookie value for a valid, unused, unexpired code; None otherwise. The code is consumed either way when
        it matched, and after too many wrong attempts every outstanding code is cancelled (no guessing)."""
        with self._lock:
            held, expires = self._code, self._code_expires
            if held is None or time.monotonic() >= expires:
                self._code = None
                return None
            if not hmac.compare_digest(_digest(code), held):
                self._failures += 1
                if self._failures >= MAX_BOOTSTRAP_FAILURES:
                    self._code = None
                return None
            self._code = None  # single use: a replay finds nothing
            cookie = secrets.token_urlsafe(TOKEN_BYTES)
            self._sessions.append((_digest(cookie), _digest(client)))
            del self._sessions[:-MAX_COOKIE_SESSIONS]
            return cookie

    def valid(self, cookie: str, client: str) -> bool:
        wanted, fingerprint = _digest(cookie), _digest(client)
        with self._lock:
            return any(
                hmac.compare_digest(wanted, held) and hmac.compare_digest(fingerprint, bound)
                for held, bound in self._sessions
            )


_GATE = _Gate()


def issue_bootstrap_code() -> str:
    """For the native shell only (in process). Valid for BOOTSTRAP_SECONDS, once; replaces an unused earlier code."""
    if _current is None:
        raise RuntimeError("no launch session")
    return _GATE.issue()


def redeem_bootstrap_code(code: str, client: str) -> str | None:
    return _GATE.redeem(code, client)


def cookie_session_valid(cookie: str, client: str) -> bool:
    return _GATE.valid(cookie, client)
