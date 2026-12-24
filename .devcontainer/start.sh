#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
state="$HOME/.fieldhub"
export PATH="/usr/lib/postgresql/16/bin:$state/venv/bin:$PATH"
export PGHOST="$state" PGDATA="$state/db"
exec 9>"$state/lock"
flock -n 9 || exit 0
if [[ ! -s "$PGDATA/PG_VERSION" ]]; then
  initdb -D "$PGDATA" --encoding=UTF8 --locale=C.UTF-8 --auth-local=peer --auth-host=reject >/dev/null
fi
if ! pg_ctl status >/dev/null; then
  pg_ctl -l "$state/postgres.log" -o "-k $state -c listen_addresses=''" -w start 9>&-
fi
if ! psql -d postgres -Atc "SELECT 1 FROM pg_database WHERE datname='fieldhub'" | grep -qx 1; then
  createdb fieldhub
  rm -f "$state/initialized" "$state/planning-installed"
fi
if [[ ! -f "$state/server.conf" ]]; then
  printf '[options]\nadmin_passwd = %s\n' "$(python -c 'import secrets; print(secrets.token_hex(32))')" > "$state/server.conf"
fi
opts=(-c "$state/server.conf" -d fieldhub --db_host="$state" --data-dir="$state/data" --db-filter='^fieldhub$' --no-database-list --max-cron-threads=0)
if [[ ! -f "$state/initialized" ]]; then
  echo 'Preparing FieldHub. Initial installation takes several minutes.'
  python odoo-bin "${opts[@]}" --no-http --stop-after-init --without-demo=True \
    -i fieldhub_planning,fieldhub_access,sale_management,purchase,stock,hr_timesheet,crm,hr_attendance,hr_expense,fleet,maintenance,mrp >"$state/install.log" 2>&1 || { tail -40 "$state/install.log"; exit 1; }
  python odoo-bin shell "${opts[@]}" --no-http <<'PY'
from pathlib import Path
import secrets
key = Path.home() / '.fieldhub' / 'admin-password'
key.write_text(secrets.token_urlsafe(24) + '\n')
env.ref('base.user_admin').write({'password': key.read_text().strip()})
env['ir.config_parameter'].sudo().set_str('auth_signup.invitation_scope', 'b2b')
env.cr.commit()
PY
  touch "$state/initialized" "$state/planning-installed"
elif [[ ! -f "$state/planning-installed" ]]; then
  python odoo-bin "${opts[@]}" --no-http --stop-after-init --without-demo=True -i fieldhub_planning >"$state/planning-install.log" 2>&1 || { tail -40 "$state/planning-install.log"; exit 1; }
  touch "$state/planning-installed"
fi
if ! curl -fsS http://127.0.0.1:8069/web/login >/dev/null 2>&1; then
  nohup python odoo-bin "${opts[@]}" --http-interface=127.0.0.1 --http-port=8069 >"$state/server.log" 2>&1 </dev/null 9>&- &
  pid=$!
  for i in {1..100}; do
    kill -0 "$pid" || { tail -30 "$state/server.log"; exit 1; }
    if curl -fsS http://127.0.0.1:8069/web/login >/dev/null 2>&1; then break; fi
    sleep 1
  done
fi
curl -fsS http://127.0.0.1:8069/web/login | grep 'fieldhub-logo.webp' >/dev/null
echo 'FieldHub ready on private port 8069. Login: admin. Run cat ~/.fieldhub/admin-password in your private terminal.'
