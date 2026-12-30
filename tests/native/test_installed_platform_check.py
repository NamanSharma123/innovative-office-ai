"""Portable tests of the native smoke evidence gate (no fake executable or platform PASS)."""

import importlib.util
import unittest
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts/qa/installed_platform_check.py"
_SPEC = importlib.util.spec_from_file_location("installed_platform_check", _SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
check = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(check)


class NativeGateTests(unittest.TestCase):
    def test_distinct_native_architectures(self):
        self.assertEqual(check.native_platform("Darwin", "arm64"), "macos-arm64")
        self.assertEqual(check.native_platform("Darwin", "x86_64"), "macos-x64")
        self.assertEqual(check.native_platform("Linux", "x86_64"), "linux")
        self.assertEqual(check.native_platform("Windows", "AMD64"), "windows")
        self.assertEqual(check.native_platform("Linux", "aarch64"), "unsupported")

    def test_unavailable_capability_or_wrong_os_is_not_ready(self):
        report = {"platform": "macos-arm64", "capabilities": {
            name: {"state": "available"} for name in check.REQUIRED
        }}
        self.assertEqual(check.report_failures(report, "macos-arm64"), [])
        self.assertEqual(check.report_failures(report, "macos-x64"), ["native_platform_mismatch"])
        report["capabilities"]["editor_host"]["state"] = "blocked"
        self.assertEqual(check.report_failures(report, "macos-arm64"), ["editor_host"])

    def test_negative_smoke_results_are_not_success(self):
        smoke = {"ready": True, "host": "127.0.0.1", "port": 50123, "debug": False,
                 "ui_files": 4, "clean_shutdown": True, "parser_isolation": {"pdf": True, "ocr": True}}
        self.assertEqual(check.smoke_failures(smoke), [])
        smoke.update({"debug": True, "port": True, "host": "0.0.0.0",  # noqa: S104 - rejected report fixture
                      "clean_shutdown": False,
                      "parser_isolation": {"pdf": True, "ocr": False}})
        self.assertEqual(set(check.smoke_failures(smoke)),
                         {"host", "port", "debug", "clean_shutdown", "parser_isolation"})
