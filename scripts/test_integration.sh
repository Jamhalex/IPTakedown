#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$ROOT_DIR"

DATABASE_URL_VALUE="postgresql://iptakedown:iptakedown@localhost:5432/iptakedown_test"

if ! command -v docker >/dev/null 2>&1; then
  echo "docker not found; install Docker Engine to run integration tests."
  exit 1
fi

if ! docker compose version >/dev/null 2>&1; then
  echo "docker compose not available; install the Docker Compose plugin."
  exit 1
fi


docker compose up -d db

container_id=$(docker compose ps -q db)
if [ -z "$container_id" ]; then
  echo "db container not running"
  exit 1
fi

echo "Waiting for db healthcheck..."
status=""
for _ in $(seq 1 30); do
  status=$(docker inspect -f '{{.State.Health.Status}}' "$container_id" 2>/dev/null || true)
  if [ "$status" = "healthy" ]; then
    break
  fi
  if [ "$status" = "unhealthy" ]; then
    echo "db reported unhealthy"
    docker compose logs --tail=50 db
    exit 1
  fi
  sleep 1
  echo -n "."
done

echo ""
if [ "$status" != "healthy" ]; then
  echo "Timed out waiting for db healthcheck"
  docker compose logs --tail=50 db
  exit 1
fi

export DATABASE_URL="$DATABASE_URL_VALUE"

if [ -f "alembic.ini" ] || [ -d "alembic" ]; then
  alembic upgrade head
fi

if [ -f "manage.py" ]; then
  python manage.py migrate
fi

pytest -q
