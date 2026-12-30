"""The compiled UI shell: the only content served without a credential (SR-05).

The build output is read into memory once, from a fixed directory chosen by the launcher. A request is a
dictionary lookup, so no request text ever reaches the filesystem. Anything unexpected in the build
directory stops the launch. The files must hold no token and no user data.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from django.http import HttpRequest, HttpResponse

from core.errors import error_response

INDEX_PATH = "/"
INDEX_ALIASES = frozenset({"/app", "/app/"})
ASSET_PREFIX = "/assets/"
MAX_FILES = 200
MAX_TOTAL_BYTES = 16 * 1024 * 1024
# Fixed table: `mimetypes` reads the Windows registry, which can label scripts as text/plain.
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".woff2": "font/woff2",
}
_NAME = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,127}")


# Catch literal remote fetches before rendering. CSP and native navigation
# restrictions remain necessary for dynamic URLs.
_REMOTE = re.compile(
    rb"""(?:\b(?:src|href|action|poster)\s*=\s*["']?|url\(\s*["']?|@import\s+["']|"""
    rb"""\b(?:import|fetch|WebSocket|EventSource|sendBeacon)\s*\(\s*["'])\s*(?:https?:|wss?:)?//""",
    re.IGNORECASE,
)
_ENTRY_ASSET = re.compile(rb"""\b(?:href|src)\s*=\s*["'](/assets/[^"']+)["']""", re.IGNORECASE)


class UiBundleError(RuntimeError):
    """The message is a fixed reason without paths."""


@dataclass(frozen=True)
class Asset:
    content: bytes
    content_type: str


_active: Mapping[str, Asset] = MappingProxyType({})


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def load_bundle(directory: Path) -> Mapping[str, Asset]:
    """Read `index.html` and the flat `assets` folder. Nothing else in the directory is served."""
    index = directory / "index.html"
    assets = directory / "assets"
    try:
        if _is_link(directory) or _is_link(assets) or not index.is_file() or not assets.is_dir():
            raise UiBundleError("incomplete_or_linked_build")
        entries = [(INDEX_PATH, index)]
        for path in sorted(assets.iterdir()):
            entries.append((ASSET_PREFIX + path.name, path))
        if len(entries) > MAX_FILES:
            raise UiBundleError("too_many_files")
        bundle: dict[str, Asset] = {}
        total = 0
        for url, path in entries:
            content_type = CONTENT_TYPES.get(path.suffix)
            if _is_link(path) or not path.is_file() or not _NAME.fullmatch(path.name) or content_type is None:
                raise UiBundleError("unexpected_entry")
            total += path.stat().st_size
            if total > MAX_TOTAL_BYTES:
                raise UiBundleError("too_large")
            content = path.read_bytes()
            if path.suffix in {".html", ".css", ".js", ".svg"} and _REMOTE.search(content):
                raise UiBundleError("remote_resource")
            bundle[url] = Asset(content, content_type)
        for reference in _ENTRY_ASSET.findall(bundle[INDEX_PATH].content):
            if reference.decode("ascii", errors="replace") not in bundle:
                raise UiBundleError("missing_entry_asset")
    except OSError as error:
        raise UiBundleError("unreadable") from error
    return MappingProxyType(bundle)


def activate(bundle: Mapping[str, Asset] | None) -> None:
    global _active
    _active = bundle if bundle is not None else MappingProxyType({})


def lookup(url_path: str) -> Asset | None:
    if url_path in INDEX_ALIASES:
        url_path = INDEX_PATH
    return _active.get(url_path)


def serve(request: HttpRequest, name: str = "") -> HttpResponse:
    asset = lookup(request.path_info)
    if asset is None:
        return error_response(request, 404)
    response = HttpResponse(asset.content, content_type=asset.content_type)
    response["Content-Length"] = str(len(asset.content))
    return response
