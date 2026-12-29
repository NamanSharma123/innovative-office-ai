#!/bin/bash
# Development image only. Preserve the original signed engine and its notices.
set -euo pipefail
cd "$(dirname "$0")/../.."
test "$(uname -m)" = arm64
app="${IOAI_MAC_DIST:-build/macos-dist}/Innovative Office AI.app"
engine="${1:?Provide the path to the pinned, verified LibreOffice.app}"
target="${2:-build/Innovative-Office-AI-arm64-development.dmg}"
test ! -e "$target"
test -x "$app/Contents/Helpers/ioai-office"
stage=$(mktemp -d /private/tmp/ioai-package.XXXXXX)
echo "Private staging directory $stage"
folder="$stage/Innovative Office AI"
mkdir -p "$folder/Engine"
ditto "$engine" "$folder/Engine/LibreOffice.app"
ditto "$app" "$folder/Innovative Office AI.app"
codesign --verify --deep --strict "$folder/Innovative Office AI.app"
codesign --verify --deep --strict '-R=anchor apple generic and identifier "org.libreoffice.script" and certificate leaf[subject.OU] = "7P5S3ZLCN7" and cdhash H"55485a06e42aafb07bc99329e196c3f8731b0b28"' "$folder/Engine/LibreOffice.app"
cp NOTICE.md LICENSE "$folder/"
ditto third_party_licenses "$folder/third_party_licenses"
cat > "$folder/Development build.txt" <<'INFO'
Apple Silicon development build for local testing only. No Developer ID or notarization.
Copy the entire Innovative Office AI folder to a local Applications folder.
Keep Engine next to the app. Open Innovative Office AI.app. Do not change macOS security settings.
Save drafts before quitting. Keep recovery copy opts into private unencrypted local storage.
For upgrades, quit first and keep the previous folder until the new copy is verified.
To uninstall, quit and move only the installed folder to Trash. Local data is retained.
Review NOTICE.md and the engine's Contents/Resources/LICENSE before any redistribution.
This development image includes the original LibreOffice engine and its own license files.
Helsinki-NLP OPUS-MT English/Hindi models, converted to int8, CC BY 4.0.
Model-specific README and LICENSE files are under Contents/Resources/translation-models.
INFO
hdiutil create -quiet -volname 'Innovative Office AI Dev' -srcfolder "$stage" -fs HFS+ -format UDZO "$target"
hdiutil verify "$target"
shasum -a 256 "$target"
