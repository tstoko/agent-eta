#!/bin/sh
# End to end: the hook helper feeds a real eta-api, and a running request gets a forecast.
# Everything is in a temporary folder on a free port. Needs `make setup` once.
set -eu

root=$(cd "$(dirname "$0")/../../.." && pwd -P)
scratch="$HOME/Library/Caches/agent-eta/swift-hook"
work=$(mktemp -d)
server=
cleanup() {
    [ -z "$server" ] || kill "$server" 2>/dev/null || true
    rm -rf "${work:?}"
}
trap cleanup EXIT
trap 'exit 1' INT TERM

echo "Building the hook helper…"
swift build -c release --package-path "$root/apps/mac" --scratch-path "$scratch" \
    --product eta-claude-hook >"$work/build.log" 2>&1 || { cat "$work/build.log"; exit 1; }
helper=$(swift build -c release --package-path "$root/apps/mac" --scratch-path "$scratch" --show-bin-path)
helper="$helper/eta-claude-hook"

# The sources themselves, not the editable installs (see the Makefile).
PYTHONPATH="$root/services/api/src"
for source in "$root"/packages/*/src; do PYTHONPATH="$PYTHONPATH:$source"; done
export PYTHONPATH
python="$root/.venv/bin/python"

port=$("$python" -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')
export ETA_URL="http://127.0.0.1:$port"
export ETA_SUPPORT_DIR="$work/support"
export ETA_AUTH_MODE=local
export ETA_DATABASE_URL="sqlite:///$work/eta.db"

cd "$work"
"$root/.venv/bin/eta-api" migrate >"$work/server.log" 2>&1
"$root/.venv/bin/eta-api" serve --port "$port" >>"$work/server.log" 2>&1 &
server=$!

"$python" - "$helper" <<'PY' || { echo "--- server log"; tail -20 "$work/server.log"; exit 1; }
import json
import os
import statistics
import subprocess
import sys
import time
import urllib.request

helper, url = sys.argv[1], os.environ["ETA_URL"]


def api(path, body=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url + path, data, {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=10) as answer:
        return json.load(answer)


def hook(event, session="smoke", **fields):
    body = {"session_id": session, "cwd": "/tmp/smoke-project", "hook_event_name": event}
    began = time.perf_counter()
    done = subprocess.run(
        [helper], input=json.dumps(body | fields).encode(), capture_output=True, check=False
    )
    took = time.perf_counter() - began
    assert (done.returncode, done.stdout, done.stderr) == (0, b"", b""), done
    return took


for _ in range(100):
    try:
        api("/healthz")
        break
    except OSError:
        time.sleep(0.2)

hook("SessionStart", source="startup", model="claude-smoke")
for request in range(1, 7):
    hook("UserPromptSubmit")
    time.sleep(1.0)
    if request == 3:
        hook("PermissionRequest", tool_name="Bash")
        time.sleep(1.0)
        hook("PostToolUse", tool_name="Bash", duration_ms=200)
    hook("Stop")
hook("UserPromptSubmit")

done = api("/v1/tasks?limit=20")["items"]
running = api("/v1/tasks?state=open&limit=20")["items"]
assert [t["task_id"] for t in running] == ["cc.smoke.1.7"], running
assert sum(t["status"] == "completed" for t in done) == 6, done
assert [w["name"] for w in api("/v1/workflows")["items"]] == ["smoke-project"]

forecasts = api("/v1/tasks/forecasts", {"task_ids": ["cc.smoke.1.7"], "max_age_seconds": 0})
forecast = forecasts["forecasts"]["cc.smoke.1.7"]
print("Forecast of the seventh request, still running:")
print(json.dumps({k: forecast.get(k) for k in ("status", "predicted_finish_at")}, indent=2))
assert forecast["predicted_finish_at"]["p50"], forecast
assert not os.listdir(os.path.join(os.environ["ETA_SUPPORT_DIR"], "spool")) or all(
    name.startswith(".") for name in os.listdir(os.path.join(os.environ["ETA_SUPPORT_DIR"], "spool"))
)


def median(event, times=25, **fields):
    return statistics.median(hook(event, session="timing", **fields) for _ in range(times)) * 1000


print(f"Median time of one hook call, {25} runs each:")
print(f"  a tool call, nothing to send   {median('PostToolUse', tool_name='Read'):5.0f} ms")
print(f"  a prompt, events sent          {median('UserPromptSubmit'):5.0f} ms")
os.environ["ETA_URL"] = "http://127.0.0.1:1"
print(f"  a prompt, server off           {median('UserPromptSubmit'):5.0f} ms")
print("OK")
PY
