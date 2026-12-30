#!/bin/bash
# Development image only: one app containing all staged engines and notices.
set -euo pipefail
cd "$(dirname "$0")/../.."
test "$(uname -m)" = arm64
app="${IOAI_MAC_DIST:-build/macos-dist}/Innovative Office AI.app"
target="${1:-build/Innovative-Office-AI-arm64-development.dmg}"
test ! -e "$target"
test -x "$app/Contents/Helpers/ioai-office"
test -f "$app/Contents/Resources/IOAI-Notices/NOTICE.md"
test -f "$app/Contents/Frameworks/tesseract/libtesseract.5.dylib"
test -f "$app/Contents/Resources/tesseract/tessdata/eng.traineddata"
test -f "$app/Contents/Resources/language-data/hin.traineddata"
stage=$(mktemp -d /private/tmp/ioai-package.XXXXXX)
trap 'rm -rf -- "$stage"' EXIT
echo "Private staging directory $stage"
staged="$stage/Innovative Office AI.app"
ditto "$app" "$staged"
codesign --verify --deep --strict "$staged"
test ! -L "$staged/Contents/Helpers/LibreOffice.app"
codesign --verify --deep --strict '-R=anchor apple generic and identifier "org.libreoffice.script" and certificate leaf[subject.OU] = "7P5S3ZLCN7" and cdhash H"55485a06e42aafb07bc99329e196c3f8731b0b28"' "$staged/Contents/Helpers/LibreOffice.app"
# Require both pinned directions on a full offline image. Core-only builds can omit translation.
resources="$staged/Contents/Resources"
if [[ "${IOAI_REQUIRE_TRANSLATION:-0}" = 1 || -e "$resources/translation-models" ]]; then
  PYTHONPATH=apps/backend .venv/bin/python - "$resources" <<'PYTHON'
import sys
from pathlib import Path
from engine.translate import MODELS, verified

root = Path(sys.argv[1]) / "translation-models"
for direction in MODELS:
    pack = root / direction
    if root.is_symlink() or pack.is_symlink() or not verified(root, direction):
        raise SystemExit("Missing or altered translation pack")
    for name in ("LICENSE", "README.md"):
        notice = pack / name
        if notice.is_symlink() or not notice.is_file() or not notice.stat().st_size:
            raise SystemExit("Missing translation notice")
    print("Verified translation pack", direction)
PYTHON
fi
ln -s /Applications "$stage/Applications"
cat > "$stage/Development build.txt" <<'INFO'
Apple Silicon development build for local testing only. No Developer ID or notarization.
Drag Innovative Office AI.app to Applications (or a local per-user Applications folder).
The engine and OCR assets are inside the app. No separate installation is needed.
Do not change macOS security settings. Save drafts before quitting.
Live editor recovery copies are encrypted with a local Keychain key.
The draft editor's optional recovery copies are stored unencrypted.
Save normal document files before upgrading. Recovery copies are profile-specific.
For upgrades, quit first and keep the previous app until the new copy is verified.
To uninstall, quit and move only the app to Trash. Local data is retained.
Review Contents/Resources/IOAI-Notices and the bundled engine's own license before redistribution.
INFO
hdiutil create -quiet -volname 'Innovative Office AI Dev' -srcfolder "$stage" -fs HFS+ -format UDZO "$target"
hdiutil verify "$target"
shasum -a 256 "$target"
