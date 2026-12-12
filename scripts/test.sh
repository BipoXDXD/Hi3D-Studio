#!/bin/sh
# Run the whole offline test suite in the uv project environment, warnings as errors.
# No test may be skipped: the run fails unless unittest ends with a bare "OK".
# The paid-call guard tests need Node and the official @hi3d/hi3d-cli (see CONTRIBUTING.md).
# Extra arguments go to unittest discover, e.g. -v or -k name.
set -eu
cd "$(dirname "$0")/.."
mkdir -p work/test-tmp
log="work/test-tmp/unittest.log"
status=0
uv run python -W error -m unittest discover -s tests "$@" >"$log" 2>&1 || status=$?
cat "$log"
if [ "$status" -ne 0 ]; then
    exit "$status"
fi
last="$(tail -n 1 "$log" | tr -d '\r')"
if [ "$last" != "OK" ]; then
    echo "error: no test may be skipped; unittest ended with: $last" >&2
    exit 1
fi
