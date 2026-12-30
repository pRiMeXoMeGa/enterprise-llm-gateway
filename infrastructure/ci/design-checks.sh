#!/bin/sh
# The design checks: database rules, API files and provider translation, then a rebuild of the Control API
# file that must change nothing. Needs the test database from start-test-services.sh.
set -eu
psql="docker exec -i llm-test-postgres psql -U gateway_owner -v ON_ERROR_STOP=1"
$psql -q -d postgres -c "drop database if exists gateway_checks" -c "create database gateway_checks"
$psql -q -1 -d gateway_checks < database/schema.sql > /dev/null

echo "== Database rules"
$psql -d gateway_checks < database/tests/checks.sql | tail -n 1

echo "== API files"
PSQL="docker exec -i llm-test-postgres psql -U gateway_owner -d gateway_checks" uv run --no-sync python api/tests/check_api.py | tail -n 1

echo "== Provider translation"
uv run --no-sync python api/tests/check_providers.py | tail -n 1

echo "== The Control API file matches the database"
$psql -Atq -d gateway_checks < api/tools/columns.sql | uv run --no-sync python api/tools/build_control_api.py
git diff --exit-code -- api/ services/control/src/llm_control/data/operations.json && echo "No difference."
