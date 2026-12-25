#!/bin/bash
# Builds "Agent ETA.app" with the helper for Claude Code's hooks inside, signed for this computer only.
#
#   apps/mac/bundle/build.sh OUT_DIR
#
# Prints the path of the app. ETA_SWIFT_SCRATCH says where the build is kept between two runs; it must not be
# below the Desktop or Documents, where macOS adds attributes that codesign refuses.
set -euo pipefail

[ $# -eq 1 ] || { echo "usage: $0 OUT_DIR" >&2; exit 64; }
here="$(cd "$(dirname "$0")" && pwd)"
package="$(dirname "$here")"
scratch="${ETA_SWIFT_SCRATCH:-$HOME/Library/Caches/agent-eta/swift-pill}"
mkdir -p "$1"
out="$(cd "$1" && pwd)"

swift build --configuration release --package-path "$package" --scratch-path "$scratch" >&2
built="$(swift build --configuration release --package-path "$package" --scratch-path "$scratch" --show-bin-path)"

# All parts carry the release's number; see docs/versioning.md.
version="$(plutil -extract version raw -o - "$package/../dashboard/package.json")"

staging="$(mktemp -d "${TMPDIR:-/tmp}/agent-eta-app.XXXXXX")"
trap 'rm -rf "$staging"' EXIT
app="$staging/Agent ETA.app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Helpers" "$app/Contents/Resources"
# `cat`, because a copy would keep the attributes of files below the Desktop.
cat "$here/Info.plist" > "$app/Contents/Info.plist"
cat "$here/AppIcon.icns" > "$app/Contents/Resources/AppIcon.icns"
install -m 755 "$built/EtaPill" "$app/Contents/MacOS/EtaPill"
install -m 755 "$built/eta-claude-hook" "$app/Contents/Helpers/eta-claude-hook"
plutil -replace CFBundleShortVersionString -string "$version" "$app/Contents/Info.plist"
plutil -replace CFBundleVersion -string "$version" "$app/Contents/Info.plist"

codesign --force --sign - --identifier dev.agent-eta.hook "$app/Contents/Helpers/eta-claude-hook" 2>/dev/null
codesign --force --sign - "$app" 2>/dev/null
codesign --verify --deep --strict "$app"

# The old app is replaced only now, when the new one is complete.
rm -rf "$out/Agent ETA.app"
ditto "$app" "$out/Agent ETA.app"
echo "$out/Agent ETA.app"
