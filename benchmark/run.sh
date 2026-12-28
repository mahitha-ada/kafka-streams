#!/bin/sh
set -eu
cd "$(dirname "$0")"
project="kafkalab$(date +%s)$$"
mkdir -p results
out="results/$project"
mkdir "$out"
dc() { docker compose -p "$project" -f compose.yaml "$@"; }
cleanup() { dc down -v --remove-orphans; }
trap cleanup EXIT
trap 'exit 130' INT TERM
dc build lab
dc up -d --wait broker
status=0
dc run --rm -T --no-deps lab "$@" > "$out/report.json" || status=$?
if [ ! -s "$out/report.json" ]; then echo "No report produced" >&2; exit 1; fi
echo "Saved benchmark/$out/report.json"
exit "$status"
