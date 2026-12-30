#!/bin/bash
# Test only inside a disposable folder, never modify an actual user installation.
set -euo pipefail
cd "$(dirname "$0")/../.."
test "$(uname -sm)" = "Darwin arm64"
image="${1:?Supply the development DMG}"
previous="${2:?Supply the previous development app for upgrade testing}"
work=$(mktemp -d /private/tmp/ioai-dmg-cycle.XXXXXX)
mount="$work/volume"
app="$work/Innovative Office AI.app"
profile="$work/profile"
mkdir -m 700 "$profile" "$mount"
mounted=0
cleanup() {
  if [ "$mounted" = 1 ]; then
    hdiutil detach "$mount" || return 1
  fi
  rm -rf -- "$work"
}
trap cleanup EXIT
check_install() {
  codesign --verify --deep --strict "$app"
  local executable="$app/Contents/MacOS/Innovative Office AI"
  lipo -verify_arch arm64 "$executable"
  "$executable" --check --isolation --data-dir "$profile" > "$work/check.json"
  PYTHONPATH=scripts/qa .venv/bin/python - "$work/check.json" <<'PYTHON'
import json
import sys
from pathlib import Path
from installed_platform_check import smoke_failures

failures = smoke_failures(json.loads(Path(sys.argv[1]).read_text()))
if failures:
    raise SystemExit(failures)
PYTHON
}
hdiutil attach -readonly -nobrowse -mountpoint "$mount" "$image"
mounted=1
test -L "$mount/Applications"
ditto "$mount/Innovative Office AI.app" "$app"
hdiutil detach "$mount"
mounted=0
check_install
echo 'PASS fresh profile launch, parser checks and clean shutdown from DMG copy'
mv "$app" "$work/new.app"
mv "$profile" "$work/fresh-profile"
mkdir -m 700 "$profile"
cp -cR "$previous" "$app"
check_install
printf 'synthetic' > "$profile/retained.txt"
mv "$app" "$work/previous.app"
mv "$work/new.app" "$app"
check_install
test "$(cat "$profile/retained.txt")" = synthetic
echo 'PASS old and new executables using the same profile'
mv "$app" "$work/removed.app"
test ! -e "$app"
test "$(cat "$profile/retained.txt")" = synthetic
echo 'PASS app removal retained profile marker'
