#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
rm -rf web && cp -r ../../snowball/web web
node report-all.mjs
