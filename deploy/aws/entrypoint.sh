#!/usr/bin/env bash
set -euo pipefail

state="/var/lib/fieldhub"
db_host="${DB_HOST:-db}"
db_port="${DB_PORT:-5432}"
db_name="${POSTGRES_DB:-fieldhub}"
db_user="${POSTGRES_USER:-fieldhub}"
db_password="${POSTGRES_PASSWORD:?POSTGRES_PASSWORD is required}"
admin_passwd="${ODOO_ADMIN_PASSWD:?ODOO_ADMIN_PASSWD is required}"

mkdir -p "$state/data"

export PGPASSWORD="$db_password"
echo "Waiting for PostgreSQL at ${db_host}:${db_port}..."
for i in $(seq 1 60); do
  if pg_isready -h "$db_host" -p "$db_port" -U "$db_user" -d "$db_name" >/dev/null 2>&1; then
    break
  fi
  if [[ "$i" -eq 60 ]]; then
    echo "PostgreSQL did not become ready in time." >&2
    exit 1
  fi
  sleep 2
done
unset PGPASSWORD

cat > "$state/server.conf" <<EOF
[options]
admin_passwd = ${admin_passwd}
db_host = ${db_host}
db_port = ${db_port}
db_user = ${db_user}
db_password = ${db_password}
db_name = ${db_name}
db_filter = ^${db_name}$
data_dir = ${state}/data
list_db = False
proxy_mode = True
max_cron_threads = 1
http_interface = 0.0.0.0
http_port = 8069
EOF
chmod 600 "$state/server.conf"

opts=(-c "$state/server.conf" -d "$db_name" --without-demo=True)
apps="fieldhub_access,fieldhub_branding,fieldhub_planning,fieldhub_site,fieldhub_mep_field_finance,project,sale_management,purchase,stock,hr,hr_timesheet,hr_holidays,hr_attendance,hr_expense,calendar,contacts,crm,fleet,maintenance,mrp,spreadsheet_dashboard"

if [[ ! -f "$state/suite-installed" ]]; then
  echo "First boot: installing FieldHub app suite (this takes several minutes)..."
  python odoo-bin "${opts[@]}" --no-http --stop-after-init -i "$apps"
  python odoo-bin shell "${opts[@]}" --no-http <<'PY'
import os
import secrets
from pathlib import Path

admin = env.ref('base.user_admin')
pw = os.environ.get('FIELDHUB_ADMIN_PASSWORD', '').strip()
if not pw:
    key = Path('/var/lib/fieldhub/admin-password')
    if not key.exists():
        key.write_text(secrets.token_urlsafe(24) + '\n')
        os.chmod(key, 0o600)
    pw = key.read_text().strip()

admin.write({'password': pw})
env['ir.config_parameter'].sudo().set_str('auth_signup.invitation_scope', 'b2b')

for xmlid in (
    'fieldhub_access.group_master',
    'fieldhub_access.group_company_admin',
    'fieldhub_mep_field_finance.group_mep_finance',
    'project.group_project_manager',
    'sales_team.group_sale_manager',
    'purchase.group_purchase_manager',
    'stock.group_stock_manager',
    'hr.group_hr_manager',
    'hr_timesheet.group_timesheet_manager',
):
    group = env.ref(xmlid, raise_if_not_found=False)
    if group:
        admin.write({'group_ids': [(4, group.id)]})

if not env['fieldhub.workspace'].search_count([('company_id', '=', env.company.id)]):
    env['fieldhub.workspace'].create({
        'name': env.company.name,
        'company_id': env.company.id,
        'enabled': True,
        'admin_ids': [(4, admin.id)],
    })

env.cr.commit()
PY
  touch "$state/suite-installed"
  echo "FieldHub installation complete."
fi

exec python odoo-bin -c "$state/server.conf" -d "$db_name"
