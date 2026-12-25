#!/bin/sh
# Install or update Agent ETA for this user: the pill, the helper for Claude Code's hooks and the
# local server. See docs/mac.md.
#
#   install.sh [--prefix DIR] [--no-launch]
#
# --prefix installs below DIR instead of your home folder and starts nothing (for tests).
#
# Everything is built before anything installed is touched, so a failed update leaves the old
# version running. Claude Code's settings are not touched: that is `make mac-hooks-install`.
set -eu

script=install
root=$(cd "$(dirname "$0")/../../.." && pwd -P)
. "$root/apps/mac/install/common.sh"

[ "$(uname -s)" = Darwin ] || fail "this installs on macOS only"
[ "$(sw_vers -productVersion | cut -d. -f1)" -ge 14 ] || fail "macOS 14 or newer is needed"
command -v swift >/dev/null || fail "Swift is missing: install Xcode, or run xcode-select --install"
command -v uv >/dev/null || fail "uv is missing: see https://docs.astral.sh/uv/"
command -v npm >/dev/null && command -v node >/dev/null ||
    fail "Node.js is missing: see https://nodejs.org/"

work=$(mktemp -d)
new="$support/server/$(date -u +%Y%m%dT%H%M%S)-$$"
switched=no
cleanup() {
    rm -rf "${work:?}"
    [ "$switched" = yes ] || rm -rf "${new:?}"
}
trap cleanup EXIT
trap 'exit 1' INT TERM

echo "Building the app (the first time takes a few minutes)…"
"${ETA_BUILD_SCRIPT:-$root/apps/mac/bundle/build.sh}" "$work/app"
built="$work/app/Agent ETA.app"
[ -x "$built/Contents/Helpers/eta-claude-hook" ] || fail "the build made no app with the helper"
executable=$(plutil -extract CFBundleExecutable raw "$built/Contents/Info.plist")

dashboard=${ETA_DASHBOARD_DIST:-}
if [ -z "$dashboard" ]; then
    echo "Building the dashboard…"
    (
        cd "$root"
        if [ ! -f node_modules/.package-lock.json ] ||
            [ package-lock.json -nt node_modules/.package-lock.json ]; then
            npm ci
        fi
        npm run build -w @agent-eta/dashboard
        node infra/release/dashboard-notices.mjs apps/dashboard/dist
    )
    dashboard="$root/apps/dashboard/dist"
fi
[ -f "$dashboard/index.html" ] || fail "there is no built dashboard in $dashboard"

echo "Installing the server…"
umask 077
for folder in "$support" "$support/bin" "$support/data" "$support/logs" "$support/server"; do
    mkdir -p "$folder"
    chmod 700 "$folder"
done
: >"$support/.agent-eta" # marks the folder as ours, for uninstall.sh

# Outside the checkout and without its environment, so that nothing installed points into it.
cd "$work"
unset VIRTUAL_ENV PYTHONPATH
uv --directory "$root" export --frozen --no-dev --package eta-api --no-emit-workspace \
    --quiet --output-file "$work/requirements.txt"
uv --directory "$root" export --frozen --no-dev --package eta-api --no-hashes --quiet \
    --output-file "$work/all.txt"
sed -n 's|^-e \./||p' "$work/all.txt" >"$work/members"
[ -s "$work/members" ] || fail "uv.lock names no packages of this repository"
while read -r member; do
    uv build --quiet --wheel --out-dir "$work/wheels" "$root/$member"
done <"$work/members"
uv venv --quiet --no-project --python 3.12 --python-preference only-managed "$new/venv"
uv pip install --quiet --python "$new/venv/bin/python" --requirement "$work/requirements.txt"
set --
for wheel in "$work"/wheels/*.whl; do
    name=${wheel##*/}
    set -- "$@" "${name%%-*}"
done
uv pip install --quiet --python "$new/venv/bin/python" --no-deps --no-index --refresh \
    --find-links "$work/wheels" "$@"
ditto "$dashboard" "$new/dashboard"

database="$support/data/eta.db"
if [ -f "$database" ]; then
    "$new/venv/bin/python" -I -c '
import sqlite3, sys
old, copy = sqlite3.connect(sys.argv[1]), sqlite3.connect(sys.argv[2])
old.backup(copy)' "$database" "$support/data/eta-before-update.db"
fi
(cd "$support" && ETA_DATABASE_URL="sqlite:///$database" "$new/venv/bin/eta-api" migrate) \
    >"$work/migrate.log" 2>&1 || {
    cat "$work/migrate.log" >&2
    fail "the data could not be brought up to date; if there was any, a copy is in $support/data"
}

# Everything is prepared next to what it replaces, then renamed into place.
helper="$support/bin/eta-claude-hook"
cp "$built/Contents/Helpers/eta-claude-hook" "$helper.new"
chmod 700 "$helper.new"
cp "$root/apps/mac/install/server.sh" "$support/server.sh.new"
mkdir -p "$apps" "$agents"
rm -rf "${app:?}.new" "${app:?}.old"
ditto "$built" "$app.new"
# What each login item starts: LABEL PROGRAM...  (plutil's -replace adds to a list on some versions.)
login_item() {
    label=$1
    shift
    "$new/venv/bin/python" -I -c '
import plistlib, sys
template, target, *program = sys.argv[1:]
with open(template, "rb") as file:
    item = plistlib.load(file)
item["ProgramArguments"] = program
with open(target, "wb") as file:
    plistlib.dump(item, file, sort_keys=False)' \
        "$root/apps/mac/install/$label.plist" "$work/$label.plist" "$@"
}
login_item dev.agent-eta.server /bin/sh "$support/server.sh"
login_item dev.agent-eta.pill "$app/Contents/MacOS/$executable"

previous=$(readlink "$support/server/current" 2>/dev/null || true)
switch_to() {
    rm -f "${support:?}/server/next"
    ln -s "$1" "$support/server/next"
    mv -f -h "$support/server/next" "$support/server/current"
}
switched=yes
switch_to "$new"
[ ! -f "$helper" ] || cp -p "$helper" "$helper.old"
mv -f "$helper.new" "$helper"
mv -f "$support/server.sh.new" "$support/server.sh"
[ ! -d "$app" ] || mv "$app" "$app.old"
mv "$app.new" "$app"
for label in dev.agent-eta.server dev.agent-eta.pill; do
    mv -f "$work/$label.plist" "$agents/$label.plist"
done

# Stop it, and start it again from what is installed now.
restart() {
    launchctl bootout "gui/$(id -u)/$1" 2>/dev/null || true
    tries=0
    # Right after `bootout` the old one may still be ending.
    until launchctl bootstrap "gui/$(id -u)" "$agents/$1.plist" 2>/dev/null; do
        tries=$((tries + 1))
        [ "$tries" -lt 50 ] || return 1
        sleep 0.2
    done
}
answers() {
    tries=0
    until curl -sf --max-time 1 http://127.0.0.1:8791/healthz >/dev/null; do
        tries=$((tries + 1))
        [ "$tries" -lt 60 ] || return 1
        sleep 0.5
    done
}
if [ "$launch" = yes ]; then
    echo "Starting…"
    if ! { restart dev.agent-eta.server && answers; }; then
        [ -n "$previous" ] || fail "the server does not answer; see $support/logs/server.log"
        switch_to "$previous"
        [ ! -f "$helper.old" ] || mv -f "$helper.old" "$helper"
        if [ -d "$app.old" ]; then
            rm -rf "${app:?}"
            mv "$app.old" "$app"
        fi
        restart dev.agent-eta.server || true
        rm -rf "${new:?}"
        fail "the new server does not answer, so the old one is back; see $support/logs/server.log"
    fi
    pkill -u "$(id -u)" -f "$app/Contents/MacOS/" 2>/dev/null || true
    restart dev.agent-eta.pill || echo "The pill did not start; it starts at your next login." >&2
fi

rm -rf "${app:?}.old"
rm -f "${helper:?}.old"
for old in "$support"/server/[0-9]*; do
    [ "$old" = "$new" ] || [ "$old" = "$previous" ] || rm -rf "${old:?}"
done

echo
echo "Installed."
echo "  App:        $app"
echo "  Dashboard:  http://127.0.0.1:8791/dashboard/"
echo "  Your data:  $support/data"
[ "$launch" = yes ] || echo "Nothing was started."
echo "To connect Claude Code: make mac-hooks-show, then make mac-hooks-install"
