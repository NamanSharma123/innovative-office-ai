"""Run the shared synthetic tests with the installed Mac worker and bundled language files."""
import os
import sys
from pathlib import Path

import pytest


def main() -> int:
    if sys.platform != "darwin":
        raise SystemExit("Requires macOS")
    contents = Path(os.environ["IOAI_TEST_BUNDLE"]).resolve(strict=True) / "Contents"
    binary = contents / "MacOS/Innovative Office AI"
    if not binary.is_file():
        raise SystemExit("Missing app executable")
    os.environ["IOAI_TRANSLATION_MODELS"] = str(contents / "Resources/translation-models")
    # Match the worker routing in tests/native/test_macos_parsers.py.
    sys.executable = str(binary)
    sys.frozen = True
    sys._MEIPASS = str(contents / "Frameworks")
    return pytest.main(["-q", "-ra", "tests/engine/test_ocr.py", "tests/engine/test_ocr_service.py",
                        "tests/engine/test_translate.py", "tests/engine/test_vault.py",
                        "tests/security/test_signed_and_locker.py"])


if __name__ == "__main__":
    raise SystemExit(main())
