#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== python syntax =="
find snowball device-status tests -name '*.py' -print0 | xargs -0 python3 -m py_compile

echo "== js syntax =="
find snowball device-status -name '*.js' -print0 | xargs -0 -n1 node --check

echo "OK"