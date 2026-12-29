#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
state="$HOME/.fieldhub"
export PATH="/usr/lib/postgresql/16/bin:$state/venv/bin:$PATH"
export PGHOST="$state" PGDATA="$state/db"
exec 9>"$state/lock"
flock -n 9 || exit 0
# Validate selections before touching the database. Existing installations also
# need the optional PDF parser, since setup.sh runs only on container creation.
selected=$(python .devcontainer/fieldhub_apps.py --file "$state/optional-apps" --extra "${FIELDHUB_APPS:-}")
python -c 'from pdfminer.high_level import extract_text' 2>/dev/null ||
  python -m pip install -r .devcontainer/fieldhub-requirements.txt
if [[ ! -s "$PGDATA/PG_VERSION" ]]; then
  initdb -D "$PGDATA" --encoding=UTF8 --locale=C.UTF-8 --auth-local=peer --auth-host=reject >/dev/null
fi
if ! pg_ctl status >/dev/null; then
  pg_ctl -l "$state/postgres.log" -o "-k $state -c listen_addresses=''" -w start 9>&-
fi
if ! psql -d postgres -Atc "SELECT 1 FROM pg_database WHERE datname='fieldhub'" | grep -qx 1; then
  createdb fieldhub
  rm -f "$state/suite-installed" "$state/code-version" "$state/initialized" "$state/planning-installed"
fi
if [[ ! -f "$state/server.conf" ]]; then
  printf '[options]\nadmin_passwd = %s\n' "$(python -c 'import secrets; print(secrets.token_hex(32))')" > "$state/server.conf"
fi
opts=(-c "$state/server.conf" -d fieldhub --db_host="$state" --data-dir="$state/data" --db-filter='^fieldhub$' --no-database-list --max-cron-threads=1)
apps=fieldhub_access,fieldhub_branding,fieldhub_planning,fieldhub_site,fieldhub_mep_field_finance,fieldhub_dashboard,project,sale_management,purchase,stock,hr,hr_timesheet,hr_holidays,hr_attendance,hr_expense,calendar,contacts,crm,fleet,maintenance,mrp,spreadsheet_dashboard
if [[ ! -f "$state/suite-installed" ]]; then
  echo 'Preparing FieldHub. Installing all apps takes several minutes.'
  # -u brings modules from an earlier setup up to date; -i adds the rest.
  update=(); [[ -f "$state/initialized" ]] && update=(-u fieldhub_access,fieldhub_planning)
  python odoo-bin "${opts[@]}" --no-http --stop-after-init --without-demo=True \
    -i "$apps,$selected" "${update[@]}" >"$state/install.log" 2>&1 || { tail -40 "$state/install.log"; exit 1; }
  python odoo-bin shell "${opts[@]}" --no-http <<'PY'
from pathlib import Path
import secrets
admin = env.ref('base.user_admin')
key = Path.home() / '.fieldhub' / 'admin-password'
if not key.exists():
    key.write_text(secrets.token_urlsafe(24) + '\n')
    admin.write({'password': key.read_text().strip()})
    env['ir.config_parameter'].sudo().set_str('auth_signup.invitation_scope', 'b2b')
for xmlid in ('fieldhub_access.group_master', 'fieldhub_access.group_company_admin',
              'fieldhub_mep_field_finance.group_mep_finance', 'project.group_project_manager',
              'sales_team.group_sale_manager', 'purchase.group_purchase_manager', 'stock.group_stock_manager',
              'hr.group_hr_manager', 'hr_timesheet.group_timesheet_manager'):
    group = env.ref(xmlid, raise_if_not_found=False)
    if group:
        admin.write({'group_ids': [(4, group.id)]})
if not env['fieldhub.workspace'].search_count([('company_id', '=', env.company.id)]):
    env['fieldhub.workspace'].create({'name': env.company.name, 'company_id': env.company.id,
                                      'enabled': True, 'admin_ids': [(4, admin.id)]})
env.cr.commit()
PY
  touch "$state/initialized" "$state/suite-installed"
fi
# Module names come exclusively from the allowlist. Check actual DB state,
# including after a restore where the filesystem markers can be stale.
missing_apps() {
  psql -X -v ON_ERROR_STOP=1 -d fieldhub -Atc "
    SELECT string_agg(wanted.name, ',' ORDER BY wanted.name)
    FROM unnest(string_to_array('$selected', ',')) AS wanted(name)
    WHERE NOT EXISTS (SELECT 1 FROM ir_module_module m
                      WHERE m.name = wanted.name AND m.state = 'installed')"
}
missing=$(missing_apps)
# Apply new FieldHub code to the database whenever it has changed.
version=$(find addons/fieldhub_* -type f ! -path '*__pycache__*' -print0 | sort -z | xargs -0 sha256sum | sha256sum | cut -d' ' -f1)
if [[ -n "$missing" || "$(cat "$state/code-version" 2>/dev/null)" != "$version" ]]; then
  echo 'Updating FieldHub to the latest code. This takes a few minutes.'
  # The running server still holds the old code, so stop it first.
  pkill -f 'odoo-bin.*--http-port=8069' || true
  for i in {1..60}; do pgrep -f 'odoo-bin.*--http-port=8069' >/dev/null || break; sleep 1; done
  if pgrep -f 'odoo-bin.*--http-port=8069' >/dev/null; then
    echo 'FieldHub server still running. Aborting upgrade.' >&2
    exit 1
  fi
  upgrade=fieldhub_dashboard,fieldhub_access,fieldhub_branding,fieldhub_planning,fieldhub_site,fieldhub_mep_field_finance
  if [[ ",$selected," == *,fieldhub_operations,* && ",$missing," != *,fieldhub_operations,* ]]; then
    upgrade+=,fieldhub_operations
  fi
  install=()
  if [[ -n "$missing" ]]; then install=(-i "$missing" --without-demo=True); fi
  python odoo-bin "${opts[@]}" --no-http --stop-after-init "${install[@]}" \
    -u "$upgrade" \
    >"$state/update.log" 2>&1 || { tail -40 "$state/update.log"; exit 1; }
  remaining=$(missing_apps)
  if [[ -n "$remaining" ]]; then
    echo "Missing FieldHub apps after upgrade: $remaining" >&2
    exit 1
  fi
  # A new module is not installed by an upgrade, so ask for it.
  python odoo-bin "${opts[@]}" --no-http --stop-after-init -i fieldhub_dashboard \
    >>"$state/update.log" 2>&1 || { tail -40 "$state/update.log"; exit 1; }
  echo "$version" >"$state/code-version"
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
