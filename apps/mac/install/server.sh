#!/bin/sh
# The installed server. launchd starts it at login; it is a copy in the support folder.
set -eu
umask 077

support=$(cd "$(dirname "$0")" && pwd)
log="$support/logs/server.log"
mkdir -p "$support/logs" "$support/data"

# Keep the log small: beyond 5 MB only its last megabyte stays.
cut_log() {
    [ -f "$log" ] && [ "$(stat -f %z "$log")" -gt 5000000 ] || return 0
    tail -c 1000000 "$log" >"$log.cut" && cat "$log.cut" >"$log"
    rm -f "${log:?}.cut"
}
cut_log
exec >>"$log" 2>&1
# $$ stays the server's number after `exec` below; the loop ends with it.
(while sleep 600 && kill -0 $$ 2>/dev/null; do cut_log; done) &

export ETA_AUTH_MODE=local
export ETA_DATABASE_URL="sqlite:///$support/data/eta.db"
export ETA_DASHBOARD_DIR="$support/server/current/dashboard"
cd "$support"
# Loopback only: that is the default address of `serve`.
exec "$support/server/current/venv/bin/eta-api" serve --port "${ETA_PORT:-8791}"
