import base64
import uuid
import psycopg2
from odoo import api, fields, models, Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools.binary import BinaryBytes
from odoo.addons.fieldhub_access.models.policy import TRADES

LOCKED = {'state', 'sync_attempts', 'last_sync_error'}


class Company(models.Model):
    _inherit = 'res.company'
    mep_labour_cost_source = fields.Selection(
        [('capture', 'Site captures'), ('timesheet', 'Timesheets')], required=True, default='capture',
        string='Project labour cost comes from', help='Only one source posts labour cost, to avoid counting it twice.')
    mep_day_rate = fields.Float('Default site day rate', help='Used for labour captured in the field.')


class Project(models.Model):
    _inherit = 'project.project'
    mep_user_ids = fields.Many2many('res.users', 'mep_project_user_rel', string='MEP site team')
    mep_boq_ids = fields.One2many('mep.boq.line', 'project_id')
    mep_retention_percent = fields.Float('Default retention %', default=5, groups='fieldhub_mep_field_finance.group_mep_field_approver,project.group_project_manager')


class Stage(models.Model):
    _inherit = 'project.project.stage'
    mep_practical_completion = fields.Boolean('Practical completion')


class Capture(models.Model):
    _name = 'mep.site.capture'
    _description = 'Daily log'
    _order = 'capture_date desc, id desc'

    project_id = fields.Many2one('project.project', required=True)
    company_id = fields.Many2one(related='project_id.company_id', store=True)
    phase_id = fields.Many2one('project.task', domain="[('project_id', '=', project_id)]")
    capture_date = fields.Date(required=True, default=fields.Date.context_today)
    captured_by = fields.Many2one('res.users', readonly=True, default=lambda s: s.env.user)
    trade = fields.Selection(TRADES, required=True, default='mechanical')
    labour_lines = fields.One2many('mep.capture.labour', 'capture_id', copy=True)
    material_lines = fields.One2many('mep.capture.material', 'capture_id', copy=True)
    progress_lines = fields.One2many('mep.capture.progress', 'capture_id', copy=True)
    state = fields.Selection([(s, s.title()) for s in ('draft', 'queued', 'synced', 'posted', 'rejected')],
                             default='draft', readonly=True, copy=False)
    client_uuid = fields.Char('Client UUID', required=True, copy=False, default=lambda s: str(uuid.uuid4()))
    sync_attempts = fields.Integer(readonly=True, copy=False)
    last_sync_error = fields.Text(readonly=True, copy=False)
    note = fields.Text()
    weather = fields.Char()
    delays = fields.Text('Delays and incidents')
    workers = fields.Integer('Workers on site', compute='_workers', store=True)
    photo_ids = fields.Many2many('ir.attachment', string='Site photos', readonly=True, copy=False)
    analytic_line_ids = fields.Many2many('account.analytic.line', readonly=True, copy=False)
    _uuid = models.Constraint('UNIQUE(client_uuid)', 'This capture was already received.')

    @api.depends('labour_lines.headcount')
    def _workers(self):
        for r in self:
            r.workers = sum(r.labour_lines.mapped('headcount'))

    @api.depends('project_id', 'capture_date', 'trade')
    def _compute_display_name(self):
        for r in self:
            r.display_name = '%s / %s / %s' % (r.project_id.name or self.env._('New log'), r.capture_date, dict(TRADES).get(r.trade, ''))

    @api.model_create_multi
    def create(self, vals_list):
        if any((LOCKED | {'analytic_line_ids', 'captured_by', 'photo_ids'}) & v.keys() for v in vals_list):
            raise AccessError(self.env._('Status is set by the workflow.'))
        return super().create(vals_list)

    def write(self, vals):
        if (LOCKED | {'analytic_line_ids', 'captured_by', 'client_uuid', 'photo_ids'}) & vals.keys():
            raise AccessError(self.env._('Status is set by the workflow.'))
        if any(r.state == 'posted' for r in self):
            raise UserError(self.env._('Posted captures are locked.'))
        return super().write(vals)

    def _set(self, vals):
        return super(Capture, self).write(vals)

    def unlink(self):
        if any(r.state == 'posted' for r in self):
            raise UserError(self.env._('Posted captures cannot be deleted.'))
        return super().unlink()

    def action_submit(self):
        """Post cost and progress once. Calling again is a no-op."""
        self.check_access('write')
        for rec in self:
            self.env.cr.execute('SELECT id FROM mep_site_capture WHERE id=%s FOR UPDATE', [rec.id])
            rec.invalidate_recordset()
            if rec.state != 'posted':
                rec._post()
        return True

    def _post(self):
        rec = self.sudo()
        project = rec.project_id
        if not (rec.labour_lines or rec.material_lines or rec.progress_lines
                or any((rec[f] or '').strip() for f in ('note', 'weather', 'delays'))):
            raise ValidationError(self.env._('Record work, materials, progress or a note.'))
        if not project.account_id:
            project._create_analytic_account()
        base = {'account_id': project.account_id.id, 'date': rec.capture_date, 'mep_capture_id': rec.id,
                'company_id': rec.company_id.id or self.env.company.id}
        vals = [dict(base, name=self.env._('Labour: %s', dict(TRADES)[l.trade]), amount=-l.cost)
                for l in rec.labour_lines
                if (rec.company_id or self.env.company).mep_labour_cost_source == 'capture']
        for line in rec.material_lines:
            line._mep_consume()
            move, delivery = line.delivery_consumed_move_id, line.delivery_move_line_id
            name = ' / '.join(filter(None, [rec.display_name, delivery.picking_id.name, line.product_id.display_name]))
            vals.append(dict(base, name=name, amount=-line.cost, mep_capture_line_id=line.id,
                             mep_move_id=move.id, mep_move_line_id=delivery.id))
        lines = self.env['account.analytic.line'].sudo().create(vals)
        for p in rec.progress_lines:
            p.boq_line_id._add_qty(p.qty_done)
            p.percent_complete = p.boq_line_id.percent_complete
        rec._set({'state': 'posted', 'last_sync_error': False, 'analytic_line_ids': [Command.set(lines.ids)]})

    def action_reject(self):
        self.check_access('write')
        if not self.env.user.has_group('fieldhub_mep_field_finance.group_mep_field_approver'):
            raise AccessError(self.env._('Only approvers can reject.'))
        for rec in self.sudo():
            self.env.cr.execute('SELECT id FROM mep_site_capture WHERE id=%s FOR UPDATE', [rec.id])
            rec.invalidate_recordset()
            if rec.state == 'rejected':
                continue
            if rec.state == 'posted':
                for p in rec.progress_lines:
                    p.boq_line_id._add_qty(-p.qty_done)
                for line in rec.material_lines.filtered('delivery_consumed_move_id'):
                    move = line.delivery_consumed_move_id
                    line._mep_move(move.location_dest_id, move.location_id, move.quantity, move.id)
                rec.analytic_line_ids.unlink()
            rec._set({'state': 'rejected'})

    def _add_photos(self, photos):
        if not isinstance(photos, list) or len(photos) > 6:
            raise ValidationError(self.env._('Attach up to six photos.'))
        files = []
        for index, data in enumerate(photos):
            raw = base64.b64decode(str(data).split(',')[-1])
            if not raw.startswith(b'\xff\xd8\xff') or len(raw) > 3_000_000:
                raise ValidationError(self.env._('Photos must be JPEG files under 3 MB.'))
            files.append({'name': 'site-%s.jpg' % (index + 1), 'raw': BinaryBytes(raw), 'mimetype': 'image/jpeg',
                          'res_model': self._name, 'res_id': self.id})
        if files:
            self.check_access('write')
            self._set({'photo_ids': [Command.set(self.env['ir.attachment'].sudo().create(files).ids)]})

    @api.model
    def _sync_batch(self, records):
        """Create and post a batch; report each record separately."""
        if not isinstance(records, list) or len(records) > 100:
            raise UserError(self.env._('Send a list of up to 100 records.'))
        results = []
        for data in records:
            key = data.get('client_uuid') if isinstance(data, dict) else None
            status, error = 'error', False
            try:
                if not key:
                    raise ValidationError(self.env._('client_uuid is required.'))
                with self.env.cr.savepoint():
                    rec = self.search([('client_uuid', '=', key)])
                    if rec.state in ('posted', 'rejected'):
                        status = 'duplicate' if rec.state == 'posted' else 'rejected'
                    else:
                        if not rec:
                            vals = {k: data[k] for k in ('client_uuid', 'project_id', 'phase_id',
                                                         'capture_date', 'trade', 'note', 'weather', 'delays') if k in data}
                            for f in ('labour_lines', 'material_lines', 'progress_lines'):
                                vals[f] = [Command.create(line) for line in data.get(f, [])]
                            rec = self.create(vals)
                            rec._add_photos(data.get('photos') or [])
                        rec._set({'state': 'queued', 'sync_attempts': rec.sync_attempts + 1})
                        try:
                            with self.env.cr.savepoint():
                                rec.action_submit()
                            status = 'posted'
                        except (UserError, AccessError) as e:
                            error = str(e)
                            rec._set({'last_sync_error': error})
            except (UserError, AccessError, ValueError, TypeError, KeyError,
                    psycopg2.IntegrityError) as e:
                error = str(e)
            results.append({'client_uuid': key, 'status': status, 'error': error})
        return results


class Line(models.AbstractModel):
    _name = 'mep.capture.line'
    _description = 'Capture line'
    capture_id = fields.Many2one('mep.site.capture', required=True, ondelete='cascade', index=True)

    def _open(self):
        if any(l.sudo().capture_id.state == 'posted' for l in self):
            raise UserError(self.env._('Posted captures are locked.'))

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines._open()
        return lines

    def write(self, vals):
        if not self.env.su:
            self._open()
        res = super().write(vals)
        if not self.env.su:
            self._open()
        return res

    def unlink(self):
        self._open()
        return super().unlink()


class Labour(models.Model):
    _name = 'mep.capture.labour'
    _inherit = 'mep.capture.line'
    _description = 'Captured labour'
    trade = fields.Selection(TRADES, required=True, default='mechanical')
    headcount = fields.Integer(required=True, default=1)
    hours = fields.Float(required=True, string='Hours per person')
    day_rate = fields.Float(required=True, default=lambda s: s.env.company.sudo().mep_day_rate)
    hours_per_day = fields.Float(required=True, default=8)
    cost = fields.Float(compute='_cost', store=True)
    _positive = models.Constraint('CHECK(headcount >= 0 AND hours >= 0 AND day_rate >= 0 AND hours_per_day > 0)',
                                  'Labour values cannot be negative.')

    @api.depends('headcount', 'hours', 'day_rate', 'hours_per_day')
    def _cost(self):
        for l in self:
            l.cost = l.headcount * l.hours * l.day_rate / (l.hours_per_day or 8)


class Material(models.Model):
    _name = 'mep.capture.material'
    _inherit = 'mep.capture.line'
    _description = 'Captured material'
    product_id = fields.Many2one('product.product', required=True)
    qty = fields.Float(required=True)
    uom = fields.Many2one(related='product_id.uom_id', string='Unit')
    unit_cost = fields.Float(compute='_unit_cost', store=True, readonly=False, precompute=True)
    source = fields.Selection([('warehouse', 'Warehouse'), ('van', 'Van'), ('site', 'Site')], default='site')
    cost = fields.Float(compute='_cost', store=True)
    _positive = models.Constraint('CHECK(qty >= 0 AND unit_cost >= 0)', 'Material values cannot be negative.')

    @api.depends('product_id')
    def _unit_cost(self):
        for l in self:
            l.unit_cost = l.product_id.sudo().with_company(l.capture_id.company_id or self.env.company).standard_price

    @api.depends('qty', 'unit_cost')
    def _cost(self):
        for l in self:
            l.cost = l.qty * l.unit_cost


class Progress(models.Model):
    _name = 'mep.capture.progress'
    _inherit = 'mep.capture.line'
    _description = 'Captured progress'
    boq_line_id = fields.Many2one('mep.boq.line', required=True, ondelete='restrict')
    qty_done = fields.Float(required=True)
    percent_complete = fields.Float(readonly=True)
    _positive = models.Constraint('CHECK(qty_done >= 0)', 'Quantity cannot be negative.')

    @api.constrains('boq_line_id', 'capture_id')
    def _same_project(self):
        if any(l.sudo().boq_line_id.project_id != l.sudo().capture_id.project_id for l in self):
            raise ValidationError(self.env._('The BOQ line belongs to another project.'))


class Timesheet(models.Model):
    _inherit = 'account.analytic.line'

    def _timesheet_postprocess_values(self, values):
        result = super()._timesheet_postprocess_values(values)
        for line in self.sudo():
            # Site-managed projects are costed from captures; timesheets keep the hours only.
            company = line.project_id.company_id or line.company_id
            if line.project_id.mep_user_ids and company.mep_labour_cost_source == 'capture' \
                    and 'amount' in result[line.id]:
                result[line.id]['amount'] = 0
        return result


class SiteDiary(models.Model):
    _inherit = 'fieldhub.site.record'

    @api.model_create_multi
    def create(self, vals_list):
        default = self.env.context.get('default_kind')
        if any(v.get('kind', default) == 'diary' for v in vals_list):
            raise UserError(self.env._('The site diary is now part of the Daily log.'))
        return super().create(vals_list)

    def action_issue(self):
        # Diaries started before the merge can still be finished.
        for r in self.filtered(lambda x: x.kind == 'diary' and x.state == 'draft' and not x.manpower):
            logs = self.env['mep.site.capture'].sudo().search([
                ('project_id', '=', r.sudo().project_id.native_id.id),
                ('capture_date', '=', r.diary_date), ('state', '=', 'posted')])
            r.manpower = sum(logs.mapped('workers'))
        return super().action_issue()


class SecureProject(models.Model):
    _inherit = 'fieldhub.secure.project'

    def _handover_sheets(self):
        logs = self.env['mep.site.capture'].sudo().search(
            [('project_id', '=', self.sudo().native_id.id), ('state', '=', 'posted')], order='capture_date, id')
        return super()._handover_sheets() + [(
            'daily-log.csv', ['Date', 'Trade', 'Workers', 'Weather', 'Work done', 'Delays and incidents'],
            [[l.capture_date, l.trade, l.workers, l.weather or '', l.note or '', l.delays or ''] for l in logs])]
