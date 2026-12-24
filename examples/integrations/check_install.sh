#!/bin/sh
# Install the SDK and the mapper into throwaway environments outside the workspace, with and
# without each extra, and check what imports and what the missing ones say.
set -eu
repo=$(cd "$(dirname "$0")/../.." && pwd)
sdk="$repo/packages/py_sdk"
otel="$repo/packages/otel_mapper"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"

cat > check.py <<'PY'
import importlib
import sys
from importlib.metadata import distributions

kind = sys.argv[1]
installed = {d.metadata["Name"] for d in distributions()}


def imports(module: str) -> None:
    importlib.import_module(module)


def asks_for(module: str, extra: str) -> None:
    try:
        importlib.import_module(module)
    except ImportError as exc:
        assert extra in str(exc), f"{module} without its extra says: {exc}"
    else:
        raise AssertionError(f"{module} imported without {extra}")


imports("universal_eta")
if kind == "sdk":
    assert installed == {"universal-eta"}, f"the SDK alone pulled in {installed}"
    asks_for("universal_eta.integrations.openai_agents", "universal-eta[openai-agents]")
elif kind == "agents":
    imports("universal_eta.integrations.openai_agents")
elif kind == "otel":
    assert installed == {"universal-eta", "universal-eta-otel"}, installed
    imports("eta_otel")
    asks_for("eta_otel.live", "universal-eta-otel[sdk]")
elif kind == "otelsdk":
    imports("eta_otel.live")
print(f"{kind}: ok ({len(installed)} packages)")
PY

check() {
  name=$1
  shift
  uv venv -q -p 3.12 "$name"
  VIRTUAL_ENV="$work/$name" uv pip install -q "$@"
  "$work/$name/bin/python" -I check.py "$name"
}

check sdk "$sdk"
check agents "$sdk[openai-agents]"
check otel "$sdk" "$otel"
check otelsdk "$sdk" "$otel[sdk]"

echo '{"resourceSpans":[]}' > empty.json
"$work/otel/bin/eta-otel" import empty.json --dry-run > /dev/null
echo "eta-otel: ok"

# What the developer guide says to do in a uv project.
uv init -q --no-workspace -p 3.12 project
cd project
uv add -q --editable "$sdk[openai-agents]" "$otel[sdk]"
uv run --no-sync python -I -c 'import eta_otel.live, universal_eta.integrations.openai_agents'
echo "uv add: ok"
