#!/usr/bin/env bash
# Starts, checks and stops the local dev stack the tests run against: PostgreSQL from
# db-postgresql-runlist and the API from restapi-spring-runlist, both in Docker on this machine.
# The same script runs locally (sibling clones) and in GitHub Actions (checkouts under stack/).
#
#   scripts/dev-stack.sh up       start what isn't running yet, then wait until the API answers
#   scripts/dev-stack.sh wait     wait until the API answers
#   scripts/dev-stack.sh status   show the containers and whether the API answers
#   scripts/dev-stack.sh down     stop the API and the database (data volume kept)
#   scripts/dev-stack.sh reset    reload the seed (db `make reset`), then restart the API
#   scripts/dev-stack.sh sweep    delete leftover test users (t<run>.*) of interrupted runs
#
# Environment: DB_REPO, API_REPO (default: ../db-postgresql-runlist, ../restapi-spring-runlist),
# BASE_URL (default http://localhost:8081/api/v1), API_BUILD=false to start a prebuilt image.
# The suite itself refuses non-local hosts too (src/runlist_tests/config.py); this is the second lock.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DB_REPO="${DB_REPO:-$ROOT/../db-postgresql-runlist}"
API_REPO="${API_REPO:-$ROOT/../restapi-spring-runlist}"
BASE_URL="${BASE_URL:-http://localhost:8081/api/v1}"
API_BUILD="${API_BUILD:-true}"
DB_CONTAINER=music-db-postgres

log() { printf '\033[1;34m[dev-stack]\033[0m %s\n' "$*"; }
die() { printf '\033[1;31m[dev-stack]\033[0m %s\n' "$*" >&2; exit 1; }

require_dev() {
  local host
  host=$(sed -E 's#^[a-z]+://([^/:]+).*#\1#' <<<"$BASE_URL")
  case "$host" in
    localhost|127.0.0.1|::1|host.docker.internal) ;;
    *) die "BASE_URL=$BASE_URL is not the local dev stack. This script and the tests only touch dev." ;;
  esac
}

api_up() { curl -fsS -m 5 -o /dev/null "$BASE_URL/reference/playlist-roles" 2>/dev/null; }
db_up() { [[ "$(docker inspect -f '{{.State.Health.Status}}' "$DB_CONTAINER" 2>/dev/null)" == healthy ]]; }

wait_api() {
  local tries=${1:-60}
  log "Waiting for the API at $BASE_URL ..."
  for ((i = 1; i <= tries; i++)); do
    if api_up; then log "API is up."; return 0; fi
    sleep 3
  done
  die "The API didn't answer at $BASE_URL. Logs: docker logs music-api"
}

up() {
  require_dev
  if api_up; then log "API already answers at $BASE_URL: using the running stack."; return 0; fi
  [[ -d "$DB_REPO" ]] || die "Database repo not found at $DB_REPO (set DB_REPO, or clone oggmont/db-postgresql-runlist next to this repo)."
  [[ -d "$API_REPO" ]] || die "API repo not found at $API_REPO (set API_REPO, or clone oggmont/restapi-spring-runlist next to this repo)."
  if db_up; then
    log "Database already running."
  else
    log "Starting the database ($DB_REPO) ..."
    (cd "$DB_REPO" && docker compose up -d --wait postgres)
  fi
  [[ -f "$API_REPO/.env" ]] || die "$API_REPO/.env is missing (make env there, or see docs/RUNNING.md)."
  log "Starting the API ($API_REPO) ..."
  if [[ "$API_BUILD" == true ]]; then
    (cd "$API_REPO" && docker compose up -d --build --wait)
  else
    (cd "$API_REPO" && docker compose up -d --no-build --wait)
  fi
  wait_api
}

down() {
  log "Stopping the API and the database (the data volume is kept) ..."
  [[ -d "$API_REPO" ]] && (cd "$API_REPO" && docker compose down) || true
  [[ -d "$DB_REPO" ]] && (cd "$DB_REPO" && docker compose down) || true
}

reset() {
  require_dev
  log "Reloading the seed (this deletes everything in the dev database, including admin test rows) ..."
  (cd "$DB_REPO" && docker compose down -v && docker compose up -d --wait postgres)
  (cd "$API_REPO" && docker compose restart api)
  wait_api
}

status() {
  docker ps --filter name=music- --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'
  if api_up; then log "API answers at $BASE_URL"; else log "API does NOT answer at $BASE_URL"; fi
}

sweep() {
  require_dev
  docker inspect "$DB_CONTAINER" >/dev/null 2>&1 || die "No local $DB_CONTAINER container: nothing to sweep."
  local sql="DELETE FROM app_user WHERE username ~ '^t[0-9a-f]{6}\\.'"
  log "Deleting leftover test users (username t<6 hex>.*) from the dev database ..."
  docker exec "$DB_CONTAINER" psql -U "${POSTGRES_USER:-music}" -d "${POSTGRES_DB:-music_db}" -c "$sql"
}

case "${1:-}" in
  up) up ;;
  wait) require_dev; wait_api ;;
  down) down ;;
  reset) reset ;;
  status) status ;;
  sweep) sweep ;;
  *) sed -n '2,15p' "$0"; exit 2 ;;
esac
