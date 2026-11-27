"""Pure security decisions of the desktop window (SR-06, SR-24). No GUI imports, so they are unit tested."""

from collections.abc import MutableMapping
from urllib.parse import unquote, urlsplit

API_PREFIX = "/api/v1/"
# WebView2 resource contexts for script-initiated requests; documents, scripts, images and frames never qualify.
CREDENTIAL_CONTEXTS = frozenset({"Fetch", "XmlHttpRequest"})
# Inherited variables with these prefixes can add remote debugging, swap the browser binary or move its profile.
SCRUBBED_ENV_PREFIXES = ("WEBVIEW2_", "COREWEBVIEW2_", "PYWEBVIEW_")


def _is_origin(parts_scheme: str, netloc: str, authority: str) -> bool:
    # An exact netloc comparison also rejects user information, other hosts and other ports.
    return parts_scheme == "http" and netloc == authority


def is_app_document(url: str, authority: str) -> bool:
    """The only address the window may show: the shell at "/" with an optional fragment (hash route)."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return _is_origin(parts.scheme, parts.netloc, authority) and parts.path == "/" and not parts.query


def is_credential_request(url: str, authority: str) -> bool:
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    path = unquote(parts.path)
    return (
        _is_origin(parts.scheme, parts.netloc, authority)
        and parts.path.startswith(API_PREFIX)
        and ".." not in path.split("/")
        and "\\" not in path
    )


def should_attach_credential(request_url: str, document_url: str, context: str, authority: str) -> bool:
    """All three must hold: a script request, to this API, made while the window shows the application."""
    return (
        context in CREDENTIAL_CONTEXTS
        and is_credential_request(request_url, authority)
        and is_app_document(document_url, authority)
    )


def browser_arguments() -> str:
    """Defence in depth for offline operation. These do not prove that WebView2 makes no connections."""
    return " ".join(
        (
            "--disable-features=ElasticOverscroll",
            "--disable-background-networking",
            "--disable-component-update",
            "--disable-sync",
            "--no-proxy-server",
            # No name resolves; the application uses the 127.0.0.1 literal.
            '--host-resolver-rules="MAP * ~NOTFOUND , EXCLUDE 127.0.0.1"',
        )
    )


def harden_environment(environment: MutableMapping[str, str]) -> list[str]:
    """Removes dangerous inherited variables, then sets the browser arguments. Returns the removed names."""
    removed = sorted(name for name in environment if name.upper().startswith(SCRUBBED_ENV_PREFIXES))
    for name in removed:
        del environment[name]
    environment["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = browser_arguments()
    return removed
