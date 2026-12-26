#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

ts="$(date -u +%Y%m%dT%H%M%SZ)"
out="backups/${ts}"
mkdir -p "$out"

source .env 2>/dev/null || true
db_name="${POSTGRES_DB:-fieldhub}"
db_user="${POSTGRES_USER:-fieldhub}"

echo "Backing up PostgreSQL database '${db_name}'..."
docker compose exec -T db pg_dump -U "$db_user" -Fc "$db_name" > "${out}/${db_name}.dump"

echo "Backing up FieldHub filestore..."
docker compose exec -T fieldhub tar -C /var/lib/fieldhub -czf - data > "${out}/filestore.tar.gz"

echo "Backup saved to ${out}"
