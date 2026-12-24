#!/usr/bin/env bash
# Known vulnerabilities in everything the lock files name. Needs the network: the package names and
# versions are sent to PyPI's and npm's advisory services.
set -euo pipefail
cd "$(dirname "$0")/../.."

requirements=$(mktemp)
# Every package, for every platform: development tools and optional extras included.
uv export --frozen --all-packages --all-extras --all-groups --no-emit-workspace \
  --no-hashes --no-header --no-annotate | sed 's/ *;.*//' > "$requirements"

status=0
echo "== Python ($(grep -c '==' "$requirements") packages in uv.lock)"
uvx pip-audit==2.10.1 --no-deps --disable-pip --progress-spinner off -r "$requirements" || status=1
echo "== npm (package-lock.json)"
npm audit || status=1
exit $status
