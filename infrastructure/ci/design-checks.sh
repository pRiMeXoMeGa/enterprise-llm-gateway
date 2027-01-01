#!/bin/sh
# The design checks: database rules, API files and provider translation, then a rebuild of the Control API
# file that must change nothing. Needs the test database from start-test-services.sh.
set -eu
psql="docker exec -i llm-test-postgres psql -U gateway_owner -v ON_ERROR_STOP=1"
$psql -q -d postgres -c "drop database if exists gateway_checks" -c "create database gateway_checks"
$psql -q -1 -d gateway_checks < database/schema.sql > /dev/null

# Shows the last line of a check, and all of it when the check fails. A pipe into tail would hide a failure.
last_line() {
  if out=$("$@" 2>&1); then
    printf '%s\n' "$out" | tail -n 1
  else
    printf '%s\n' "$out"
    echo "This check failed."
    exit 1
  fi
}

echo "== Database rules"
last_line sh -c "$psql -d gateway_checks < database/tests/checks.sql"

echo "== API files"
export PSQL="docker exec -i llm-test-postgres psql -U gateway_owner -d gateway_checks"
last_line uv run --no-sync python api/tests/check_api.py

echo "== Provider translation"
last_line uv run --no-sync python api/tests/check_providers.py

echo "== The Control API file matches the database"
$psql -Atq -d gateway_checks < api/tools/columns.sql | uv run --no-sync python api/tools/build_control_api.py
git diff --exit-code -- api/ services/control/src/llm_control/data/operations.json && echo "No difference."
