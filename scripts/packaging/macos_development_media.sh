#!/bin/bash
# Assemble private, relocatable development media from a checked ARM64 DMG and existing model packs.
set -euo pipefail
umask 077
test "$(uname -sm)" = "Darwin arm64"
image="${1:?Supply the local ARM64 development DMG}"
models="${2:?Supply a local directory holding both approved add-ons}"
target="${3:?Supply a new absolute local destination}"
test -f "$image" && test ! -L "$image" || exit 1
test ! -e "$target" && test ! -L "$target" || exit 1
hdiutil verify "$image" >/dev/null
root=$(cd "$(dirname "$0")/../.." && pwd -P)
export PYTHONPATH="$root/apps/backend:$root/apps/desktop"
"$root/.venv/bin/python" "$root/scripts/packaging/macos_assistant_media.py" "$models" "$target"
cp "$image" "$target/Innovative Office AI.dmg"
cd "$target"
cat > "README.txt" <<'INFO'
Apple Silicon development media, synthetic tests only. Not signed for distribution.
Check the SHA256SUMS.txt digest against the trusted build record before use.
From this directory run shasum -a 256 -c SHA256SUMS.txt to check the media.
Open the disk image and drag the application into Applications. Respect Gatekeeper.
The app includes the editor, OCR and translation. Both Assistant packs are optional.
For a new account, run the app once and quit. Copy the two assistant-models folders
into that account's Library/Application Support/InnovativeOfficeAI directory.
Never replace existing folders. Preserve private permissions and executable bits.
Use a local Mac filesystem. Confirm model readiness in AI Assistant after relaunch.
No installation step downloads data. Keep original documents outside this preview.
INFO
find assistant-models assistant-models-lite -type f -print0 | xargs -0 shasum -a 256 > SHA256SUMS.txt
shasum -a 256 "Innovative Office AI.dmg" README.txt >> SHA256SUMS.txt
shasum -a 256 -c SHA256SUMS.txt
shasum -a 256 SHA256SUMS.txt
