#!/bin/bash
# Runs on the server and starts the version that lies in this folder. With --empty all accounts are cleared first.
set -euo pipefail
cd "$(dirname "$0")/../.."

set -a # everything from here on is visible to docker compose
source /etc/broker.env # REGION, IMAGES, DATABASE and LOGS: template.yaml has written them
VERSION=$(git rev-parse --short HEAD)
WALLET_PASSWORD=$(openssl rand -hex 24) # new ones at every start: nobody has to keep them
ORDERS_PASSWORD=$(openssl rand -hex 24)
PORTFOLIO_PASSWORD=$(openssl rand -hex 24)

# The role of the server opens the database. This key works for 15 minutes, and there is no password of an admin
PGHOST=$DATABASE PGUSER=broker PGDATABASE=postgres PGSSLMODE=require
PGPASSWORD=$(aws rds generate-db-auth-token --region "$REGION" --hostname "$DATABASE" --port 5432 --username broker)
set +a

compose() { docker compose -f docker-compose.yml -f infra/aws/compose.yml "$@"; }
sql() { psql --quiet --set ON_ERROR_STOP=1 "$@"; }

aws ecr get-login-password --region "$REGION" | docker login --username AWS --password-stdin "${IMAGES%%/*}"
compose pull --quiet

if [ "${1:-}" = --empty ]; then
    compose rm --stop --force wallet wallet-worker orders portfolio nats
    docker volume rm --force broker_nats
fi
# The queue and the databases belong together. If the queue is new, as on a new server, the databases start empty too
if ! docker volume inspect broker_nats > /dev/null 2>&1; then
    for service in wallet orders portfolio; do sql --command "DROP DATABASE IF EXISTS $service WITH (FORCE)"; done
fi

sql --set name=wallet --set password="$WALLET_PASSWORD" --file infra/aws/database.sql
sql --set name=orders --set password="$ORDERS_PASSWORD" --file infra/aws/database.sql
sql --set name=portfolio --set password="$PORTFOLIO_PASSWORD" --file infra/aws/database.sql

compose up --detach --wait --force-recreate --remove-orphans
curl --fail --silent --show-error --output /dev/null --retry 5 --retry-all-errors http://127.0.0.1:5195/
docker image prune --all --force > /dev/null # the versions before this one
echo "Version $VERSION is running"
