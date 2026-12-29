#!/bin/sh
# Starts a throwaway PostgreSQL 18, Valkey 9 and local mailbox for the tests, with new random passwords each time.
# Prints the TEST_* settings the tests read. In GitHub Actions they are also hidden from the log and saved
# for the next steps. Use:  eval "$(sh infrastructure/ci/start-test-services.sh)"
set -eu
POSTGRES_IMAGE="postgres:18.7@sha256:6ffe8a1f493d046f17c6ba72238347d9b9c63bf90d1dd385ecee394942eaf8bc"
VALKEY_IMAGE="valkey/valkey:9.2.2@sha256:4f4df4329a2987d49cc51196136f523cbba2f8bd331cca23a7d85ca058e2d28d"
MAILPIT_IMAGE="axllent/mailpit:v1.35.1@sha256:1f1a10999bb1ff72519f4d2693b1e08d878dd90f3beeb6abb5ecf1889f960721"
PG_PORT="${TEST_POSTGRES_PORT:-55433}"
VK_PORT="${TEST_VALKEY_PORT:-56379}"
MP_SMTP_PORT="${TEST_MAILPIT_SMTP_PORT:-51025}"
MP_HTTP_PORT="${TEST_MAILPIT_HTTP_PORT:-58025}"
pg_password="$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')"
vk_password="$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')"

docker rm -f llm-test-postgres llm-test-valkey llm-test-mailpit >/dev/null 2>&1 || true
docker run -d --name llm-test-postgres -p "127.0.0.1:$PG_PORT:5432" -e POSTGRES_USER=gateway_owner \
  -e POSTGRES_PASSWORD="$pg_password" -e POSTGRES_INITDB_ARGS=--auth-host=scram-sha-256 "$POSTGRES_IMAGE" >/dev/null
docker run -d --name llm-test-valkey -p "127.0.0.1:$VK_PORT:6379" "$VALKEY_IMAGE" \
  valkey-server --requirepass "$vk_password" >/dev/null
docker run -d --name llm-test-mailpit --user 1000:1000 -p "127.0.0.1:$MP_SMTP_PORT:1025" -p "127.0.0.1:$MP_HTTP_PORT:8025" \
  "$MAILPIT_IMAGE" >/dev/null

for _ in $(seq 60); do
  docker exec llm-test-postgres pg_isready -U gateway_owner -h 127.0.0.1 >/dev/null 2>&1 && break
  sleep 1
done
docker exec llm-test-postgres pg_isready -U gateway_owner -h 127.0.0.1 >/dev/null

settings="TEST_POSTGRES_HOST=127.0.0.1
TEST_POSTGRES_PORT=$PG_PORT
TEST_POSTGRES_USER=gateway_owner
TEST_POSTGRES_PASSWORD=$pg_password
TEST_VALKEY_HOST=127.0.0.1
TEST_VALKEY_PORT=$VK_PORT
TEST_VALKEY_PASSWORD=$vk_password
TEST_MAILPIT_HOST=127.0.0.1
TEST_MAILPIT_SMTP_PORT=$MP_SMTP_PORT
TEST_MAILPIT_HTTP_PORT=$MP_HTTP_PORT"

if [ -n "${GITHUB_ENV:-}" ]; then
  echo "::add-mask::$pg_password"
  echo "::add-mask::$vk_password"
  echo "$settings" >> "$GITHUB_ENV"
fi
echo "$settings" | sed 's/^/export /'
