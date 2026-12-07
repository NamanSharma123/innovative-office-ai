"""The built dashboard in a real Chromium engine, served by the real local server.

Uses headless Edge as a stand-in for WebView2, and request interception as a stand-in for the desktop
shell's credential injection: tests/native covers the real window. Skips are NOT RUN, never passes.
"""

import json
import math
import os
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from ioai_launcher.server import LocalServer

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "apps/frontend/dist"
EDGE = Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe"
RELOADS = 20


def nearest_rank(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    return round(ordered[math.ceil(fraction * len(ordered)) - 1], 1)


@pytest.fixture(scope="module")
def report(tmp_path_factory: pytest.TempPathFactory, django_db_blocker: Any) -> Iterator[dict[str, Any]]:
    # Module scope starts before the per-test database permission, and the server opens a real database file.
    with django_db_blocker.unblock():
        yield run_browser(tmp_path_factory)


def run_browser(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    node = shutil.which("node")
    if node is None or not EDGE.is_file() or not (DIST / "index.html").is_file():
        pytest.skip("NOT RUN: needs Node, Microsoft Edge and a built frontend")
    work = tmp_path_factory.mktemp("browser")
    out = Path(os.environ.get("IOAI_E2E_REPORT_DIR") or work / "out")
    out.mkdir(parents=True, exist_ok=True)
    server = LocalServer(work / "data", ui_directory=DIST)
    session = server.start()
    try:
        request = {
            "url": f"{session.origin}/", "token": session.token, "edge": str(EDGE),
            "profile": str(work / "profile"), "outDir": str(out), "reloads": RELOADS,
        }
        result = subprocess.run(  # noqa: S603 - fixed argument list; input goes through stdin
            [node, str(ROOT / "tests/e2e/browser_check.mjs")], input=json.dumps(request), capture_output=True,
            text=True, encoding="utf-8", timeout=240, check=False,
        )
        assert result.returncode == 0, result.stderr[-2000:]
        data: dict[str, Any] = json.loads(result.stdout)
        assert session.token not in result.stdout + result.stderr
    finally:
        assert server.stop()
    log = (work / "data/logs/app.log").read_text(encoding="utf-8")
    assert session.token not in log
    warm = data.get("loads", [])[1:]
    if warm:
        summary: dict[str, Any] = {
            "browser": data.get("browserVersion"), "first_load_ready_ms": round(data["loads"][0]["readyMs"], 1),
        }
        for key in ("fcpMs", "readyMs"):
            # The paint entry is sometimes not published yet; missing samples are counted, never zeroed.
            values = [load[key] for load in warm if load[key] is not None]
            summary[f"warm_{key}_samples"] = len(values)
            for percent in (50, 95):
                summary[f"warm_{key}_p{percent}"] = nearest_rank(values, percent / 100) if values else None
        data["summary"] = summary
    (out / "browser-report.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
    assert "error" not in data, (data["error"], data.get("problems"))
    return data


def test_without_a_credential_the_page_is_refused_and_stops(report: dict[str, Any]) -> None:
    """TEST-UI-01"""
    assert "no secure session" in report["noSession"]["alert"]
    assert report["noSession"]["apiRequests"] == 1
    assert all("401" in problem for problem in report["noSession"]["problems"])


def test_policy_allows_the_build_and_nothing_remote_is_requested(report: dict[str, Any]) -> None:
    """TEST-UI-03: page requests only; browser and OS processes are not captured (TEST-OFF-01)."""
    assert report["csp"] == [] and report["noSession"]["csp"] == []
    assert report["foreignRequests"] == []
    assert report["problems"] == []


def test_the_token_stays_in_memory(report: dict[str, Any]) -> None:
    """TEST-SEC-01"""
    assert report["leaks"] == {"dom": False, "url": False, "cookie": "", "localStorage": 0, "sessionStorage": 0}
    assert report["requestsWithToken"] == 0


def test_other_screens_load_lazily(report: dict[str, Any]) -> None:
    """TEST-UI-01"""
    scripts = [name for name in report["initialResources"] if name.endswith(".js")]
    # The entry bundle and the two shared modules the bundler splits from it. A screen's own file (Templates, Jobs,
    # Settings, Recent and the rest) appearing here means it is no longer loaded on demand.
    names = sorted(name.rsplit("/", 1)[-1].split("-")[0] for name in scripts)
    assert "index" in names and set(names) <= {"index", "ui", "api"} and len(names) == len(set(names)), scripts


def test_keyboard_navigation_and_visible_focus(report: dict[str, Any]) -> None:
    """TEST-UI-04: automated Tab/Enter checks only; no screen reader or manual review."""
    order = report["tabOrder"]
    assert [item["text"] for item in order] == [
        "Skip to content", "Home", "Recent", "Writer", "Sheets", "Slides", "Templates", "PDF Studio",
    ]
    assert all(item["outline"] != "none" for item in order)
    assert report["keyboardNavigation"]["text"] == "Recent"
    assert report["skipTarget"] == "content"


def test_no_horizontal_overflow(report: dict[str, Any]) -> None:
    """TEST-UI-01"""
    assert len(report["layout"]) == 15 * 3 * 2  # every screen, three widths, both themes
    assert [row for row in report["layout"] if row["pageOverflow"] > 0 or row["mainOverflow"] > 0] == []
    # Only the content area scrolls: the page itself never gets a second scrollbar.
    assert [row for row in report["layout"] if row["pageOverflowY"] > 0] == []


def test_text_contrast(report: dict[str, Any]) -> None:
    """TEST-UI-04: computed text contrast against WCAG AA ratios, both themes."""
    assert sum(row["checked"] for row in report["contrast"]) > 200
    assert [row for row in report["contrast"] if row["failures"]] == []


def test_a_real_backup_job_runs_from_the_interface(report: dict[str, Any]) -> None:
    """TEST-UI-07"""
    assert "Back up application data" in report["jobRow"] and "Completed" in report["jobRow"]


def test_client_timing_is_recorded(report: dict[str, Any]) -> None:
    """TEST-UI-02"""
    actions = {row[0] for row in report["timingRows"]}
    assert {"navigate", "load diagnostics"} <= actions
    assert report["summary"]["warm_readyMs_samples"] == RELOADS
