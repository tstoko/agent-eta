#!/bin/sh
# Remove Agent ETA. The collected data stays unless --delete-data is given.
#
#   uninstall.sh [--prefix DIR] [--delete-data] [--no-launch]
set -eu

script=uninstall
root=$(cd "$(dirname "$0")/../../.." && pwd -P)
given_prefix=no
for argument; do
    [ "$argument" != --prefix ] || given_prefix=yes
done
. "$root/apps/mac/install/common.sh"
if [ "$given_prefix" = yes ]; then
    settings="$prefix/.claude/settings.json"
else
    settings=${CLAUDE_SETTINGS:-$prefix/.claude/settings.json}
fi

# Claude Code first: hooks left behind without the helper would fail at every prompt.
python3 "$root/apps/mac/install/claude_hooks.py" uninstall --settings "$settings" \
    --command "$support/bin/eta-claude-hook" ||
    fail "nothing was removed. Correct $settings, or take the eta-claude-hook entries out of it."

if [ "$launch" = yes ]; then
    launchctl bootout "gui/$(id -u)/dev.agent-eta.pill" 2>/dev/null || true
    launchctl bootout "gui/$(id -u)/dev.agent-eta.server" 2>/dev/null || true
    pkill -u "$(id -u)" -f "$app/Contents/MacOS/" 2>/dev/null || true
    # The pill's position on screen.
    defaults delete dev.agent-eta.pill 2>/dev/null || true
fi
rm -f "${agents:?}/dev.agent-eta.pill.plist" "${agents:?}/dev.agent-eta.server.plist"
rm -rf "${app:?}"

# Only in a folder the installer marked, and only what it or the helper made there.
if [ ! -f "$support/.agent-eta" ]; then
    echo "Removed. There was no Agent ETA folder at $support."
    exit 0
fi
rm -rf "${support:?}/bin" "${support:?}/server" "${support:?}/server.sh" \
    "${support:?}/state" "${support:?}/spool" "${support:?}/logs"
if [ "$delete" = yes ]; then
    rm -rf "${support:?}/data"
    rm -f "${support:?}/.agent-eta"
    rmdir "$support" 2>/dev/null || true
    echo "Removed, with your data."
else
    echo "Removed. Your data stays in $support/data"
    echo "To delete it as well: make mac-uninstall DELETE_DATA=1"
fi
