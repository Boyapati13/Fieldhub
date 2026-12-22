# SPDX-License-Identifier: LGPL-3.0-or-later
from datetime import timedelta
from zoneinfo import ZoneInfo
from markupsafe import Markup
from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError
from odoo.addons.fieldhub_access.models.policy import ROLES

STAFF = [(key, label) for key, label in ROLES if key not in ('client', 'supplier')]


class Pattern(models.Model):
    _name = 'fieldhub.shift.template'
    _inherit = 'fieldhub.scoped'
    _description = 'Shift template'

    name = fields.Char(required=True)
    workspace_id = fields.Many2one('fieldhub.workspace', required=True, ondelete='restrict')
    role = fields.Selection(STAFF, required=True)
    hours = fields.Float(required=True, default=8)
    _hours = models.Constraint('CHECK(hours > 0 AND hours <= 24)', 'Use a duration up to 24 hours.')


class Shift(models.Model):
    _name = 'fieldhub.shift'
    _inherit = 'fieldhub.scoped'
    _description = 'Project shift'
    _order = 'start_at, id'
    edit_key = fields.Char(copy=False, readonly=True)
    _edit_unique = models.Constraint('UNIQUE(edit_key)', 'Update already saved.')

    name = fields.Char(required=True)
    package_id = fields.Many2one('fieldhub.work.package', required=True, ondelete='restrict', index=True)
    project_id = fields.Many2one(related='package_id.project_id', store=True, index=True)
    workspace_id = fields.Many2one(related='package_id.workspace_id', store=True)
    pattern_id = fields.Many2one('fieldhub.shift.template', ondelete='restrict')
    role = fields.Selection(STAFF, required=True, default='employee')
    member_id = fields.Many2one('fieldhub.membership', ondelete='restrict', index=True)
    worker_id = fields.Many2one(related='member_id.user_id', store=True, index=True)
    start_at = fields.Datetime(required=True, index=True)
    end_at = fields.Datetime(required=True)
    site = fields.Char()
    sale_id = fields.Many2one('sale.order', ondelete='restrict')
    task_id = fields.Many2one('project.task', ondelete='restrict')
    state = fields.Selection([('draft', 'Draft'), ('published', 'Published'), ('cancelled', 'Cancelled')],
                             default='draft', required=True, copy=False)
    repeat_count = fields.Integer(default=1, copy=False, string='Copies')
    interval = fields.Selection([('1', 'Daily'), ('7', 'Weekly'), ('14', 'Fortnightly')], default='7', required=True)
    hours = fields.Float(compute='_measure', store=True, string='Allocated hours')
    worked = fields.Float(string='Hours worked', copy=False)
    billable = fields.Float(string='Billable hours', copy=False)
    remaining = fields.Float(compute='_measure', store=True, string='Remaining hours')
    progress = fields.Float(compute='_measure', store=True, aggregator='avg')
    _valid = models.Constraint('CHECK(end_at > start_at AND worked >= 0 AND billable >= 0 AND billable <= worked)',
                               'Check shift dates, hours and billing.')
    # Half-open ranges allow adjacent shifts. Two concurrent transactions cannot double book.
    _overlap = models.Constraint("""EXCLUDE USING gist
        (int4range(worker_id, worker_id, '[]') WITH &&, tsrange(start_at,end_at,'[)') WITH &&)
        WHERE (worker_id IS NOT NULL AND state <> 'cancelled')""", 'This person already has a shift at that time.')

    @api.depends('start_at', 'end_at', 'worked')
    def _measure(self):
        for row in self:
            hours = (row.end_at-row.start_at).total_seconds()/3600 if row.end_at and row.start_at else 0
            row.hours = hours
            row.remaining = max(0, hours-row.worked)
            row.progress = min(100, 100*row.worked/hours) if hours > 0 else 0

    @api.onchange('pattern_id', 'start_at')
    def _apply_pattern(self):
        if self.pattern_id:
            self.name = self.pattern_id.name
            self.role = self.pattern_id.role
            if self.start_at:
                self.end_at = self.start_at + timedelta(hours=self.pattern_id.hours)

    def write(self, vals):
        if {'worker_id', 'package_id'} & vals.keys():
            raise AccessError('Create a separate shift to change work package.')
        return super().write(vals)

    def _eligible(self, grant):
        self.ensure_one()
        return (grant.active and grant.user_id.active and grant.role == self.role
                and self.package_id in grant.package_ids and self.project_id == grant.project_id
                and (not grant.access_until or grant.access_until >= self.end_at)
                and grant in self.env['fieldhub.membership'].with_user(grant.user_id)._current())

    def _available(self, grant):
        if self.sudo().search_count([('id', '!=', self.id), ('worker_id', '=', grant.user_id.id),
                ('state', '!=', 'cancelled'), ('start_at', '<', self.end_at), ('end_at', '>', self.start_at)]):
            return False
        return not self.env['hr.leave'].sudo().search_count([
            ('employee_id.user_id', '=', grant.user_id.id), ('state', '=', 'validate'),
            ('date_from', '<', self.end_at), ('date_to', '>', self.start_at)])

    @api.constrains('member_id', 'role', 'package_id', 'pattern_id', 'sale_id', 'task_id', 'state', 'start_at', 'end_at')
    def _validate_shift(self):
        for shift in self:
            if shift.state == 'cancelled':
                continue
            if shift.sale_id:
                shift.sale_id.check_access('read')
                if shift.sale_id.company_id != shift.workspace_id.company_id or shift.sale_id.state != 'sale':
                    raise ValidationError('Select a confirmed order from this company.')
            if shift.task_id:
                shift.task_id.check_access('read')
                if shift.task_id.project_id != shift.project_id.native_id:
                    raise ValidationError('Select a task on the linked project.')
            s = shift.sudo()
            if s.pattern_id and s.pattern_id.workspace_id != s.workspace_id:
                raise ValidationError('Template belongs to another workspace.')
            if s.workspace_id.valid_until and s.end_at > s.workspace_id.valid_until:
                raise ValidationError('Shift exceeds company access.')
            if s.member_id and not (s._eligible(s.member_id) and s._available(s.member_id)):
                raise ValidationError('Check assignment, role, time off and overlapping shifts.')

    @api.model
    def _save_drafts(self, edits, zone):
        from datetime import datetime
        from uuid import UUID
        from math import isfinite
        for change in edits:
            if not isinstance(change, dict):
                raise ValueError()
            nonce = str(UUID(change['key']))
            if self.search_count([('edit_key', '=', nonce)]):
                continue
            local = datetime.strptime(change['start'], '%Y-%m-%dT%H:%M')
            start = local.replace(tzinfo=zone).astimezone(ZoneInfo('UTC')).replace(tzinfo=None)
            duration = float(change['hours'])
            if not isfinite(duration) or not 0 < duration <= 24 or not 2000 <= start.year <= 2099:
                raise ValueError()
            name = str(change['name']).strip()
            if not 1 <= len(name) <= 160 or change['role'] not in dict(STAFF):
                raise ValueError()
            package = self.env['fieldhub.work.package'].browse(int(change['package'])).exists()
            if not package:
                raise AccessError('Package unavailable.')
            package.check_access('read')
            vals = dict(name=name, role=change['role'], start_at=start,
                        end_at=start+timedelta(hours=duration), edit_key=nonce)
            if change['id']:
                shift = self.browse(int(change['id'])).exists()
                if (not shift or shift.state != 'draft' or shift.package_id != package
                        or shift.write_date.isoformat() != change['version']):
                    raise ValidationError('Draft changed.')
                shift.write(vals)
            else:
                self.create(dict(vals, package_id=package.id, state='draft'))

    def action_plan(self):
        self.check_access('write')
        self._check_workspace()
        for row in self.sorted('start_at'):
            if row.member_id or row.state != 'draft':
                continue
            s = row.sudo()
            pool = self.env['fieldhub.membership'].sudo().search([
                ('project_id', '=', s.project_id.id), ('role', '=', s.role)], order='id')
            for grant in pool:
                if s._eligible(grant) and s._available(grant):
                    row.member_id = grant
                    break

    def action_repeat(self):
        self.check_access('read')
        self._check_workspace()
        if len(self) > 200 or any(not 1 <= r.repeat_count <= 52 for r in self):
            raise ValidationError('Select up to 200 shifts and 1–52 copies.')
        zone = ZoneInfo(self.env.user.tz or 'UTC')
        utc = ZoneInfo('UTC')
        for row in self:
            for n in range(1, row.repeat_count+1):
                local = row.start_at.replace(tzinfo=utc).astimezone(zone)
                start = (local + timedelta(days=n*int(row.interval))).astimezone(utc).replace(tzinfo=None)
                row.copy({'start_at': start, 'end_at': start+(row.end_at-row.start_at), 'state': 'draft'})

    def action_publish(self):
        self.check_access('write')
        self._check_workspace()
        for row in self.filtered(lambda s: s.state == 'draft'):
            row.state = 'published'
            s = row.sudo()
            grants = s.member_id or self.env['fieldhub.membership'].sudo().search([
                ('project_id', '=', s.project_id.id), ('role', '=', s.role)])
            for grant in grants:
                if grant.user_id.email and s._eligible(grant):
                    self.env['mail.mail'].sudo().with_context({}).create({
                        'subject': 'FieldHub schedule update', 'email_to': grant.user_id.email, 'auto_delete': True,
                        'body_html': Markup('<a href="%s/fieldhub/schedule">Review your schedule and open shifts</a>') % s.get_base_url()})

    def action_cancel(self):
        self.write({'state': 'cancelled'})

    @api.model
    def _mine(self):
        grants = self.env['fieldhub.membership']._current()
        shifts = self.sudo().search([('state', '=', 'published'), ('end_at', '>', fields.Datetime.now()),
            ('package_id', 'in', grants.package_ids.ids), ('member_id', 'in', grants.ids + [False])])
        return [(s, g) for s in shifts for g in grants if s._eligible(g) and (not s.member_id or s.member_id == g)]

    @api.model
    def _respond(self, shift_id, action):
        self.env.cr.execute('SELECT id FROM fieldhub_shift WHERE id=%s FOR UPDATE', [shift_id])
        for shift, grant in self._mine():
            if shift.id != shift_id or shift.start_at <= fields.Datetime.now():
                continue
            if action == 'claim' and not shift.member_id:
                return shift.with_context({}).write({'member_id': grant.id})
            if action == 'release' and shift.member_id == grant:
                return shift.with_context({}).write({'member_id': False})
        raise AccessError('Shift unavailable.')


class Sale(models.Model):
    _inherit = 'sale.order'

    def action_fieldhub_plan(self):
        self.ensure_one()
        self.check_access('read')
        if self.state != 'sale' or not self.env.user.has_group('fieldhub_access.group_company_admin'):
            raise AccessError('Planning requires a confirmed order and planner permissions.')
        return {'type': 'ir.actions.act_window', 'name': 'Plan order', 'res_model': 'fieldhub.shift',
                'view_mode': 'form', 'target': 'current', 'context': {'default_sale_id': self.id,
                'default_name': self.name}}


class ProjectBudget(models.Model):
    _inherit = 'fieldhub.secure.project'

    currency_id = fields.Many2one(related='workspace_id.company_id.currency_id')
    expected_cost = fields.Monetary()
    expected_revenue = fields.Monetary()
    actual_cost = fields.Monetary(compute='_actuals')
    actual_revenue = fields.Monetary(compute='_actuals')
    margin_variance = fields.Monetary(compute='_actuals')

    @api.depends('expected_cost', 'expected_revenue', 'native_id')
    def _actuals(self):
        for p in self:
            account = p.sudo().native_id.account_id
            amounts = self.env['account.analytic.line'].sudo().search(
                [('account_id', '=', account.id)]).mapped('amount') if account else []
            p.actual_cost = -sum(a for a in amounts if a < 0)
            p.actual_revenue = sum(a for a in amounts if a > 0)
            p.margin_variance = p.actual_revenue - p.actual_cost - p.expected_revenue + p.expected_cost


class ProjectTask(models.Model):
    _inherit = 'project.task'

    fh_start = fields.Datetime(string='Planned start', index=True, groups='base.group_user')
    fh_ticket = fields.Boolean(string='Support ticket', copy=False, groups='base.group_user')
    fh_ticket_state = fields.Selection([('new','New'), ('working','In progress'), ('waiting','Waiting for customer'),
                                        ('resolved','Resolved')], default='new', copy=False, groups='base.group_user')

    def action_as_ticket(self):
        self.check_access('write')
        self.write({'fh_ticket': True, 'fh_ticket_state': 'new'})
        return {'type':'ir.actions.act_window', 'res_model':'project.task', 'res_id':self.ensure_one().id,
                'view_mode':'form', 'name':'Support ticket'}

    def action_align_dependencies(self):
        self.check_access('write')
        # Sort the selected tasks by their predecessors. Never reschedule hidden or unselected tasks.
        pending = self
        while pending:
            ready = pending.filtered(lambda task: not (task.depend_on_ids & pending))
            if not ready:
                raise ValidationError('Circular dependencies.')
            for task in ready:
                due = max(filter(None, task.depend_on_ids.mapped('date_deadline')), default=None)
                if due and task.fh_start and task.date_deadline and due > task.fh_start:
                    if task.date_deadline <= task.fh_start:
                        raise ValidationError('Deadline must follow the planned start.')
                    task.write({'fh_start': due, 'date_deadline': due + (task.date_deadline-task.fh_start)})
            pending -= ready
