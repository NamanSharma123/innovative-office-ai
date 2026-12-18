"""TEST-SEC-30..: the one-time bootstrap code and the HttpOnly cookie session (ADR 0010 D1, owner-approved).

Abuse cases first: replay, expiry, guessing, wrong Host, wrong method, cross-site use, a cookie without the fixed
header, another client, a new launch, and a credential in a log. Real middleware and URL routing; no mocks of the
boundary."""

import logging
import time
from typing import Any

import pytest
from django.test import Client

from core import runtime

AGENT = "IOAI-test-webview/1.0"


def client() -> Client:
    return Client(raise_request_exception=False)


def launch(session: runtime.Session, code: str, agent: str = AGENT, c: Client | None = None, **extra: Any) -> Any:
    headers = {"HTTP_HOST": session.authority, "HTTP_USER_AGENT": agent, **extra}
    return (c or client()).get("/launch", {"code": code}, **headers)


def api(session: runtime.Session, c: Client, agent: str = AGENT, header: str | None = "1", **extra: Any) -> Any:
    headers: dict[str, Any] = {"HTTP_HOST": session.authority, "HTTP_USER_AGENT": agent, **extra}
    if header is not None:
        headers["HTTP_X_IOAI_REQUEST"] = header
    return c.get("/api/v1/health/", **headers)


def signed_in(session: runtime.Session) -> Client:
    c = client()
    response = launch(session, runtime.issue_bootstrap_code(), c=c)
    assert response.status_code == 303
    return c


def test_a_valid_code_gives_a_httponly_samesite_cookie_and_leaves_the_address(session: runtime.Session) -> None:
    response = launch(session, runtime.issue_bootstrap_code())
    assert response.status_code == 303 and response["Location"] == "/"
    morsel = response.cookies[runtime.COOKIE_NAME]
    assert morsel["httponly"] and morsel["samesite"] == "Strict" and morsel["path"] == "/"
    assert not morsel["max-age"] and not morsel["expires"]  # a session cookie: gone with the web view
    assert len(morsel.value) >= runtime.MIN_TOKEN_LENGTH
    assert response.content == b"" and session.token not in str(response.headers)


def test_the_cookie_session_works_only_with_the_fixed_header_and_the_same_client(session: runtime.Session) -> None:
    c = signed_in(session)
    assert api(session, c).status_code == 200
    assert api(session, c, header=None).status_code == 401  # a forged cross-site request cannot send it
    assert api(session, c, header="0").status_code == 401
    assert api(session, c, agent="curl/8").status_code == 401  # a copied cookie on another client
    assert api(session, client()).status_code == 401  # no cookie


def test_a_code_works_once(session: runtime.Session) -> None:
    code = runtime.issue_bootstrap_code()
    assert launch(session, code).status_code == 303
    again = launch(session, code)
    assert again.status_code == 401 and runtime.COOKIE_NAME not in again.cookies


def test_an_expired_code_is_refused(session: runtime.Session, monkeypatch: pytest.MonkeyPatch) -> None:
    code = runtime.issue_bootstrap_code()
    real = time.monotonic()
    monkeypatch.setattr(time, "monotonic", lambda: real + runtime.BOOTSTRAP_SECONDS + 1)
    assert launch(session, code).status_code == 401


def test_guessing_cancels_the_code(session: runtime.Session) -> None:
    code = runtime.issue_bootstrap_code()
    for index in range(runtime.MAX_BOOTSTRAP_FAILURES):
        assert launch(session, f"wrong-{index}").status_code == 401
    assert launch(session, code).status_code == 401  # even the right code is now dead


@pytest.mark.parametrize("query", ["", "?code=", "?code=" + "A" * 129, "?code=x&code=y", "?code=x&token=y", "?token=x"])
def test_malformed_launch_requests_are_refused(session: runtime.Session, query: str) -> None:
    runtime.issue_bootstrap_code()
    response = client().get("/launch" + query, HTTP_HOST=session.authority, HTTP_USER_AGENT=AGENT)
    assert response.status_code == 401 and runtime.COOKIE_NAME not in response.cookies


def test_launch_obeys_the_loopback_rules(session: runtime.Session) -> None:
    code = runtime.issue_bootstrap_code()
    assert launch(session, code, HTTP_HOST="evil.example:80").status_code == 400  # Host check (DNS rebinding)
    assert launch(session, code, HTTP_ORIGIN="http://evil.example").status_code == 403
    posted = client().post("/launch", {"code": code}, HTTP_HOST=session.authority, HTTP_ORIGIN=session.origin)
    assert posted.status_code == 405
    assert launch(session, code).status_code == 303  # none of the refusals used the code up


def test_the_code_only_works_on_the_launch_path(session: runtime.Session) -> None:
    code = runtime.issue_bootstrap_code()
    response = client().get(f"/api/v1/health/?code={code}", HTTP_HOST=session.authority, HTTP_USER_AGENT=AGENT)
    assert response.status_code == 401 and runtime.COOKIE_NAME not in response.cookies
    assert launch(session, code).status_code == 303


def test_a_cookie_session_cannot_post_from_another_origin(session: runtime.Session) -> None:
    c = signed_in(session)
    response = c.post("/api/v1/jobs/", {}, content_type="application/json", HTTP_HOST=session.authority,
                      HTTP_USER_AGENT=AGENT, HTTP_X_IOAI_REQUEST="1", HTTP_ORIGIN="http://evil.example")
    assert response.status_code == 403
    no_origin = c.post("/api/v1/jobs/", {}, content_type="application/json", HTTP_HOST=session.authority,
                       HTTP_USER_AGENT=AGENT, HTTP_X_IOAI_REQUEST="1")
    assert no_origin.status_code == 403


def test_a_new_launch_or_shutdown_ends_every_cookie_session(session: runtime.Session) -> None:
    c = signed_in(session)
    assert api(session, c).status_code == 200
    runtime.configure(session)  # the same launch configured again: nothing carries over
    assert api(session, c).status_code == 401
    c2 = signed_in(session)
    assert api(session, c2).status_code == 200
    runtime.configure(None)
    assert api(session, c2).status_code == 503  # shut down: fail closed


def test_a_code_cannot_be_issued_without_a_launch() -> None:
    runtime.configure(None)
    with pytest.raises(RuntimeError):
        runtime.issue_bootstrap_code()


def test_only_a_few_cookie_sessions_exist(session: runtime.Session) -> None:
    clients = [signed_in(session) for _ in range(runtime.MAX_COOKIE_SESSIONS + 1)]
    assert [api(session, c).status_code for c in clients] == [401] + [200] * runtime.MAX_COOKIE_SESSIONS


def test_the_bearer_header_still_works_and_a_cookie_does_not_replace_a_wrong_one(session: runtime.Session) -> None:
    bearer = client().get("/api/v1/health/", HTTP_HOST=session.authority, HTTP_AUTHORIZATION=f"Bearer {session.token}")
    assert bearer.status_code == 200
    forged = f"{runtime.COOKIE_NAME}={session.token}"
    plain = client().get("/api/v1/health/", HTTP_HOST=session.authority, HTTP_COOKIE=forged,
                         HTTP_X_IOAI_REQUEST="1", HTTP_USER_AGENT=AGENT)
    assert plain.status_code == 401  # the launch token is not a cookie value


def test_no_credential_reaches_the_logs(session: runtime.Session, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    code = runtime.issue_bootstrap_code()
    response = launch(session, code)
    cookie = response.cookies[runtime.COOKIE_NAME].value
    launch(session, code)  # the replay is logged as a refusal, without the code
    text = caplog.text
    assert code not in text and cookie not in text and session.token not in text
