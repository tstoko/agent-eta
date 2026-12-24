#!/usr/bin/env bash
# Uses a running server the way a client does, and fails if something does not work:
#   infra/smoke-test.sh <base-url> <api-key> [curl options, such as --insecure]
# It adds one small task to the workspace of the key. What the live stream sends is kept in a
# temporary file, which is named if something fails.
set -euo pipefail
base=$1
key=$2
shift 2
plain=(curl -sS --max-time 20 "$@")
auth=(-H "Authorization: Bearer $key")
stream=$(mktemp)
stream_pid=
stop_stream() {
  if [ -n "$stream_pid" ]; then kill "$stream_pid" 2>/dev/null || true; fi
}
trap stop_stream EXIT

fail() {
  echo "FAILED: $*" >&2
  exit 1
}
# waits up to 10 s for a line in the stream
expect() {
  for _ in $(seq 1 100); do
    grep -q "$1" "$stream" && return 0
    sleep 0.1
  done
  fail "the live stream did not deliver '$1' (is a proxy buffering it?), see $stream"
}

"${plain[@]}" --fail "$base/readyz" >/dev/null || fail "not ready"
echo "ok  ready"

page=$("${plain[@]}" --fail "$base/dashboard/")
asset=$(grep -o '/dashboard/assets/[^"]*\.js' <<<"$page" | head -n 1)
"${plain[@]}" --fail -o /dev/null "$base$asset" || fail "dashboard files"
for file in THIRD_PARTY_NOTICES.txt LICENSE NOTICE; do
  "${plain[@]}" --fail -o /dev/null "$base/dashboard/assets/$file" || fail "dashboard's $file"
done
echo "ok  dashboard, its licence and notices"

code=$("${plain[@]}" -o /dev/null -w '%{http_code}' "$base/v1/runs")
[ "$code" = 401 ] || fail "a request without a key got $code instead of 401"
echo "ok  refused without a key"

curl -sS -N --max-time 60 "$@" "${auth[@]}" "$base/v1/stream" >"$stream" &
stream_pid=$!
expect '^event: ready'

id="smoke-$(date +%s)-$$"
now=$(date -u +%Y-%m-%dT%H:%M:%SZ)
body=$(
  cat <<JSON
{"events":[{"schema_version":"1.0","event_id":"$id-e","run_id":"$id-r","task_id":"$id-t",
"source_type":"manual","task_type":"user_defined","event_type":"task_started",
"occurred_at":"$now","observed_at":"$now"}]}
JSON
)
"${plain[@]}" --fail "${auth[@]}" -H 'Content-Type: application/json' -d "$body" "$base/v1/events" |
  grep -q '"accepted":1' || fail "the event was not accepted"
echo "ok  event stored"
expect '^event: change'
echo "ok  live stream delivered the change"

"${plain[@]}" --fail "${auth[@]}" "$base/v1/runs/$id-r" | grep -q "$id-t" || fail "run not readable"
echo "ok  run $id-r readable"
