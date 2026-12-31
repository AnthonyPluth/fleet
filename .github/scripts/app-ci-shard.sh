#!/usr/bin/env bash
# One shard of an app's tests, for the `sqlite` and `postgres` jobs of app-ci.yml: `fleet shard-tests run` under the
# app's own Python, from the checkout of fleet this script is in, with a process per CPU (4 to 16). What it leaves for
# the workflow to save is in OUT: ids/ (the tests this shard found and chose) and, where MEASURE is true, coverage/ and
# junit/. With TIMINGS=true it measures each test's time instead, into timings/, and no coverage.
#
# Environment: APP (the app's directory, with Poetry's .venv in it), SHARD and SHARDS, SPLIT_FROM, WEIGHTS (relative to
# the app; empty for none), MEASURE, TIMINGS, OUT, and GITHUB_REPOSITORY (its name, in lower case, names the JUnit suite).
set -euo pipefail

root=$(cd "$APP" && pwd)
mkdir -p "$OUT"
out=$(cd "$OUT" && pwd)
cd "$(dirname "${BASH_SOURCE[0]}")/../.."

processes=$(python3 -E -s -m fleet_tools.cli shard-tests jobs)
options=(--root "$root" --split-from "$SPLIT_FROM" --ids-dir "$out/ids")
if [ -n "$WEIGHTS" ]; then options+=(--weights "$WEIGHTS"); fi
arguments=(-t . -s tests --level class -j "$processes")
if [ "$TIMINGS" = true ]; then
  export TIMINGS_DIR="$out/timings"
  arguments+=(--result fleet_tools.test_results.TimingResult)
elif [ "$MEASURE" = true ]; then
  repository=${GITHUB_REPOSITORY##*/}
  export JUNIT_DIR="$out/junit" JUNIT_SUITE="${repository,,}"
  arguments+=(--coverage --coverage-rcfile pyproject.toml --result fleet_tools.test_results.JUnitResult)
fi

"$root/.venv/bin/python3" -E -s -m fleet_tools.cli shard-tests run "$SHARD" "$SHARDS" "${options[@]}" -- "${arguments[@]}"

if [ "$MEASURE" = true ] && [ "$TIMINGS" != true ]; then
  mkdir "$out/coverage"
  mv "$root/.coverage" "$out/coverage/shard-$SHARD"   # not a hidden file, which the artifact would leave out
fi
