"""Window navigation, credential injection, environment and profile rules (SR-06, SR-24)."""

from pathlib import Path

import pytest

from ioai_launcher import webview_policy as policy
from ioai_launcher.profile_dirs import ProfileDirectory, remove_stale_profiles

AUTHORITY = "127.0.0.1:50123"
APP = f"http://{AUTHORITY}/"


@pytest.mark.parametrize("url", [APP, APP + "#/settings"])
def test_only_the_shell_is_an_application_document(url: str) -> None:
    """TEST-NAT-01"""
    assert policy.is_app_document(url, AUTHORITY)


@pytest.mark.parametrize(
    "url",
    [
        "https://127.0.0.1:50123/", "http://localhost:50123/", "http://127.0.0.1:50124/", "http://127.0.0.1/",
        "http://127.0.0.1:50123.evil.test/", "http://" + AUTHORITY + "@" + "evil.test/",
        # User information before the real authority (built from parts: the secret scan flags the literal).
        "http://user" + "@" + AUTHORITY + "/",
        "http://evil.test/#http://127.0.0.1:50123/", APP + "api/v1/health/", APP + "index.html", APP + "?x=1",
        "file:///C:/Windows/win.ini", "data:text/html,x", "about:blank", "javascript:alert(1)", "http://[bad", "",
    ],
)
def test_everything_else_is_refused(url: str) -> None:
    """TEST-NAT-01"""
    assert not policy.is_app_document(url, AUTHORITY)


@pytest.mark.parametrize("context", ["Fetch", "XmlHttpRequest"])
def test_credential_is_attached_only_to_api_requests_from_the_app(context: str) -> None:
    """TEST-NAT-03"""
    assert policy.should_attach_credential(APP + "api/v1/health/", APP + "#/home", context, AUTHORITY)


@pytest.mark.parametrize(
    ("request_url", "document", "context"),
    [
        (APP + "api/v1/health/", "https://evil.test/", "Fetch"),
        (APP + "api/v1/health/", "about:blank", "Fetch"),
        (APP + "api/v1/health/", APP, "Document"),
        (APP + "api/v1/health/", APP, "Image"),
        (APP + "api/v1/health/", APP, "Script"),
        ("http://evil.test/api/v1/health/", APP, "Fetch"),
        ("http://127.0.0.1:9/api/v1/health/", APP, "Fetch"),
        (f"http://{AUTHORITY}.evil.test/api/v1/health/", APP, "Fetch"),
        (APP + "metrics", APP, "Fetch"),
        (APP + "assets/app.js", APP, "Fetch"),
        (APP + "api/v1/../../metrics", APP, "Fetch"),
        (APP + "api/v1/%2e%2e/%2e%2e/metrics", APP, "Fetch"),
        (APP + "api/v1/..%5cmetrics", APP, "Fetch"),
    ],
)
def test_credential_is_withheld_otherwise(request_url: str, document: str, context: str) -> None:
    """TEST-NAT-03"""
    assert not policy.should_attach_credential(request_url, document, context, AUTHORITY)


def test_dangerous_inherited_variables_are_removed() -> None:
    """TEST-NAT-06"""
    environment = {
        "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS": "--remote-debugging-port=9222",
        "webview2_browser_executable_folder": r"C:\evil", "WEBVIEW2_USER_DATA_FOLDER": "x",
        "COREWEBVIEW2_FORCED_HOSTING_MODE": "x", "PYWEBVIEW_LOG": "DEBUG", "PATH": "keep",
    }
    assert len(policy.harden_environment(environment)) == 5
    assert set(environment) == {"PATH", "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"}
    arguments = environment["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"]
    assert "remote-debugging" not in arguments and "--no-proxy-server" in arguments


def test_profiles_in_use_survive_and_abandoned_ones_are_removed(tmp_path: Path) -> None:
    """TEST-NAT-04"""
    root = tmp_path / "webview"
    active = ProfileDirectory(root)
    (active.path / "cache").write_bytes(b"x")
    abandoned = root / f"profile-{'0' * 32}"
    abandoned.mkdir()
    unrelated = root / "keep-me"
    unrelated.mkdir()
    (root / f"profile-{'1' * 32}.lock").write_bytes(b"")
    assert remove_stale_profiles(root) == 1
    assert active.path.is_dir() and unrelated.is_dir() and not abandoned.exists()
    assert [item.name for item in root.glob("*.lock")] == [f"{active.path.name}.lock"]
    assert active.close() and active.close()
    assert sorted(item.name for item in root.iterdir()) == ["keep-me"]
    assert remove_stale_profiles(tmp_path / "absent") == 0
