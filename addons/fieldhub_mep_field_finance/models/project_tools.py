import base64
import csv
import io

import openpyxl

from odoo import api, fields, models, Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.addons.fieldhub_access.models.policy import TRADES

HEADERS = {'code': ('code', 'item', 'item no', 'ref'), 'description': ('description', 'desc'),
           'unit': ('unit', 'uom'), 'qty': ('qty', 'quantity'), 'rate': ('rate', 'unit rate', 'price')}


class Project(models.Model):
    _inherit = 'project.project'
    mep_site_address = fields.Char('Site address')
    mep_contract_ref = fields.Char('Contract reference')
    mep_contract_value = fields.Float('BOQ value', compute='_mep_value', compute_sudo=True,
                                     groups='fieldhub_mep_field_finance.group_mep_field_approver,project.group_project_manager')

    @api.depends('mep_boq_ids.contract_amount')
    def _mep_value(self):
        for project in self:
            project.mep_contract_value = sum(project.mep_boq_ids.mapped('contract_amount'))


class Setup(models.TransientModel):
    _name = 'mep.project.setup'
    _description = 'New construction project'
    name = fields.Char('Project name', required=True)
    workspace_id = fields.Many2one('fieldhub.workspace', required=True)
    partner_id = fields.Many2one('res.partner', string='Client', required=True)
    contract_ref = fields.Char('Contract reference')
    site_address = fields.Char()
    date_start = fields.Date('Start')
    date_end = fields.Date('Planned completion')
    retention_percent = fields.Float(default=5)
    user_ids = fields.Many2many('res.users', string='Site team', domain=[('share', '=', False)])
    packages = fields.Char('Work packages', required=True, default='Mechanical, Electrical, Plumbing',
                           help='Separate with commas.')

    def action_create(self):
        self.ensure_one()
        workspace = self.workspace_id
        user = self.env.user
        if not (user.has_group('fieldhub_access.group_master') or (
                user.has_group('fieldhub_access.group_company_admin') and user in workspace.sudo().admin_ids
                and workspace.company_id in self.env.companies)):
            raise AccessError(self.env._('Only an administrator of this company can create projects.'))
        if self.date_start and self.date_end and self.date_end < self.date_start:
            raise ValidationError(self.env._('Completion cannot be before the start.'))
        names = list(dict.fromkeys(n.strip() for n in self.packages.split(',') if n.strip()))
        if not names:
            raise ValidationError(self.env._('Add at least one work package.'))
        company = workspace.company_id
        native = self.env['project.project'].sudo().with_company(company).create({
            'name': self.name, 'company_id': company.id, 'privacy_visibility': 'followers',
            'partner_id': self.partner_id.id, 'date_start': self.date_start if self.date_end else False,
            'date': self.date_end if self.date_start else False, 'mep_site_address': self.site_address,
            'mep_contract_ref': self.contract_ref, 'mep_retention_percent': self.retention_percent,
            'mep_user_ids': [Command.set(self.user_ids.ids)]})
        native.message_subscribe(partner_ids=user.partner_id.ids)
        secure = self.env['fieldhub.secure.project'].create(
            {'name': self.name, 'workspace_id': workspace.id, 'native_id': native.id})
        packages = self.env['fieldhub.work.package'].create([{'name': n, 'project_id': secure.id} for n in names])
        # Each site team member gets the grant too, so nobody is set up twice.
        # Only those allowed to grant access directly; company admins still invite.
        if self.env['fieldhub.membership'].has_access('create'):
            self.env['fieldhub.membership'].create([{'project_id': secure.id, 'user_id': u.id, 'role': 'employee',
                                                 'package_ids': [Command.set(packages.ids)]} for u in self.user_ids])
        # Company projects are private to their administrators, even from the platform administrator.
        if not native.with_env(self.env).has_access('read'):
            return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
                'type': 'success', 'sticky': True, 'next': {'type': 'ir.actions.act_window_close'},
                'message': self.env._('%s was created. Only the administrators of this company can open it.', self.name)}}
        return {'type': 'ir.actions.act_window', 'res_model': 'project.project', 'res_id': native.id,
                'view_mode': 'form', 'views': [(False, 'form')]}


class BoqImport(models.TransientModel):
    _name = 'mep.boq.import'
    _description = 'Upload a BOQ'
    project_id = fields.Many2one('project.project', required=True)
    file = fields.Binary('Excel or CSV file', required=True, attachment=False)
    filename = fields.Char()

    def _rows(self):
        raw = self.file.content
        if len(raw) > 5_000_000:
            raise UserError(self.env._('The file is larger than 5 MB.'))
        try:
            if (self.filename or '').lower().endswith('.xlsx'):
                book = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
                return [list(r) for r in book.active.iter_rows(values_only=True, max_row=5002)]
            return list(csv.reader(io.StringIO(raw.decode('utf-8-sig'))))
        except Exception:
            raise UserError(self.env._('Upload an .xlsx file or a UTF-8 .csv file.'))

    def action_import(self):
        self.ensure_one()
        self.project_id.check_access('read')
        rows = self._rows()
        if len(rows) > 5001:
            raise UserError(self.env._('Upload at most 5000 lines.'))
        header = [str(c or '').strip().lower() for c in (rows[0] if rows else [])]
        columns = {key: next((header.index(a) for a in names if a in header), None) for key, names in HEADERS.items()}
        missing = [k for k, v in columns.items() if v is None and k != 'unit']
        if missing:
            raise UserError(self.env._('Missing columns: %s', ', '.join(missing)))
        units = {u.name.lower(): u.id for u in self.env['uom.uom'].search([])}
        items, errors, seen = [], [], set()
        for number, row in enumerate(rows[1:], 2):
            cell = lambda k: row[columns[k]] if columns[k] is not None and columns[k] < len(row) else None
            if not any(str(c or '').strip() for c in row):
                continue
            code, description = str(cell('code') or '').strip(), str(cell('description') or '').strip()
            if not code and cell('qty') in (None, ''):
                continue  # section heading
            try:
                qty, rate = (float(str(cell(k)).replace(',', '')) for k in ('qty', 'rate'))
            except ValueError:
                errors.append(self.env._('Row %s: quantity and rate must be numbers.', number))
                continue
            if not code or not description or code in seen or not (0 < qty < 1e12 and 0 <= rate < 1e12):
                errors.append(self.env._('Row %s: needs a unique code, a description and positive values.', number))
            seen.add(code)
            items.append({'code': code, 'description': description, 'contract_qty': qty, 'unit_rate': rate,
                          'uom': units.get(str(cell('unit') or '').strip().lower(), False)})
        if errors or not items:
            raise UserError('\n'.join(errors[:15]) or self.env._('The file has no BOQ lines.'))
        Boq = self.env['mep.boq.line']
        existing = {l.code: l for l in Boq.search([('project_id', '=', self.project_id.id)])}
        added = updated = kept = 0
        for item in items:
            line = existing.get(item['code'])
            if not line:
                Boq.create(dict(item, project_id=self.project_id.id))
                added += 1
            elif line.certified_percent or line.sale_line_id or line.qty_installed > item['contract_qty']:
                kept += 1
            else:
                line.write(item)
                updated += 1
        return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
            'message': self.env._('%(a)s added, %(u)s updated, %(k)s left unchanged (claimed, installed or from sales).',
                                  a=added, u=updated, k=kept),
            'sticky': True, 'next': {'type': 'ir.actions.act_window_close'}}}


class Variation(models.Model):
    _inherit = 'fieldhub.site.record'
    client_value = fields.Monetary('Agreed price to client', currency_field='company_currency_id', copy=False,
                                   groups='fieldhub_mep_field_finance.group_mep_field_approver,project.group_project_manager')
    mep_boq_line_id = fields.Many2one('mep.boq.line', string='Contract line', readonly=True, copy=False)

    def write(self, vals):
        # The price is often agreed after approval, so it stays editable until billed.
        if set(vals) == {'client_value'}:
            self._need_admin()
            self._check_workspace()
            if self.sudo().mep_boq_line_id:
                raise UserError(self.env._('This variation is already in the contract.'))
            return models.Model.write(self, vals)
        if 'mep_boq_line_id' in vals:
            # Only the Add to contract action sets the link, on an otherwise locked entry.
            if not self.env.su or set(vals) != {'mep_boq_line_id'}:
                raise AccessError(self.env._('Use Add to contract.'))
            return models.Model.write(self, vals)
        return super().write(vals)

    def action_add_to_contract(self):
        self.ensure_one()
        self._need_admin()
        self.env.cr.execute('SELECT id FROM fieldhub_site_record WHERE id=%s FOR UPDATE', [self.id])
        record = self.sudo()
        record.invalidate_recordset()
        if record.kind != 'variation' or record.outcome not in ('approved', 'comments') \
                or record.state not in ('answered', 'closed'):
            raise UserError(self.env._('Only approved variations can be added.'))
        if record.mep_boq_line_id:
            raise UserError(self.env._('This variation is already in the contract.'))
        if record.client_value <= 0:
            raise UserError(self.env._('Enter the agreed price. Raise omissions with your accountant.'))
        project = record.project_id.native_id
        Boq = self.env['mep.boq.line'].sudo()
        order = self.env['sale.order'].sudo().search(
            [('project_id', '=', project.id), ('state', '=', 'sale')], limit=1, order='id')
        label = '%s %s' % (record.reference, record.name)
        if order:
            line = self.env['sale.order.line'].sudo().create({
                'order_id': order.id, 'product_id': self.env.ref('fieldhub_mep_field_finance.variation_product').id,
                'name': label, 'product_uom_qty': 1, 'price_unit': record.client_value,
                'tax_ids': [Command.set(order.order_line[:1].tax_ids.ids)]})
            order.action_mep_create_boq()
            boq = Boq.search([('sale_line_id', '=', line.id)])
        else:
            boq = Boq.create({'project_id': project.id, 'code': record.reference, 'description': label,
                              'contract_qty': 1, 'unit_rate': record.client_value})
        record.mep_boq_line_id = boq
        return True
