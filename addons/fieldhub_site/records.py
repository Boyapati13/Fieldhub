# SPDX-License-Identifier: LGPL-3.0-or-later
from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError
from odoo.addons.fieldhub_access.models.policy import TRADES

KINDS = [('rfi', 'RFI'), ('submittal', 'Submittal'), ('snag', 'Snag'),
         ('variation', 'Variation'), ('inspection', 'Inspection'), ('permit', 'Permit to work'), ('diary', 'Site diary')]
PREFIX = {'rfi': 'RFI', 'submittal': 'SUB', 'snag': 'SNG', 'variation': 'VO', 'inspection': 'ITR', 'permit': 'PTW', 'diary': 'SD'}
STATES = [('draft', 'Draft'), ('open', 'Open'), ('answered', 'Answered'),
          ('closed', 'Closed'), ('void', 'Void')]
OUTCOMES = [('approved', 'Approved'), ('comments', 'Approved with comments'),
            ('revise', 'Revise and resubmit'), ('rejected', 'Rejected')]
RESPONSE = {'response', 'outcome', 'check_ids'}
SYSTEM = {'state', 'number', 'reference', 'issued_on', 'closed_on'}


class SiteRecord(models.Model):
    _name = 'fieldhub.site.record'
    _inherit = 'fieldhub.scoped'
    _description = 'Site register entry'
    _rec_name = 'reference'
    _order = 'project_id, kind, number desc'

    kind = fields.Selection(KINDS, required=True, default='rfi')
    number = fields.Integer(readonly=True, copy=False)
    reference = fields.Char(readonly=True, copy=False, index=True)
    name = fields.Char(string='Subject', required=True)
    package_id = fields.Many2one('fieldhub.work.package', required=True, ondelete='restrict', index=True)
    project_id = fields.Many2one(related='package_id.project_id', store=True, index=True)
    workspace_id = fields.Many2one(related='package_id.workspace_id', store=True)
    company_currency_id = fields.Many2one(related='workspace_id.company_id.currency_id')
    trade = fields.Selection(TRADES, required=True, default='mechanical')
    template_id = fields.Many2one('fieldhub.itp.template', string='Test plan', ondelete='restrict')
    check_ids = fields.One2many('fieldhub.site.check', 'record_id', copy=False)
    location = fields.Char(help='Block, level, room or gridline')
    drawing_ref = fields.Char(string='Drawing / spec clause')
    revision = fields.Char(default='0')
    priority = fields.Selection([('0', 'Normal'), ('1', 'High'), ('2', 'Safety critical')], default='0')
    description = fields.Text()
    response = fields.Text(copy=False)
    outcome = fields.Selection(OUTCOMES, copy=False)
    due_date = fields.Date()
    issued_on = fields.Date(readonly=True, copy=False)
    closed_on = fields.Date(readonly=True, copy=False)
    overdue = fields.Boolean(compute='_overdue', search='_search_overdue')
    cost_impact = fields.Monetary(currency_field='company_currency_id')
    days_impact = fields.Integer(string='Programme impact (days)')
    permit_type = fields.Selection([('hot_work', 'Hot work'), ('height', 'Working at height'),
                                    ('confined', 'Confined space'), ('electrical', 'Electrical isolation'),
                                    ('excavation', 'Excavation'), ('lifting', 'Lifting operation')])
    valid_from = fields.Date()
    diary_date = fields.Date()
    weather = fields.Char()
    manpower = fields.Integer(string='Workers on site')
    delays = fields.Text(string='Delays and incidents')
    state = fields.Selection(STATES, default='draft', required=True, readonly=True, copy=False)

    _number = models.Constraint('UNIQUE(project_id, kind, number)', 'Reference already used. Save again.')
    _manpower = models.Constraint('CHECK(manpower >= 0)', 'Workers on site cannot be negative.')
    _diary = models.UniqueIndex("(package_id, diary_date) WHERE kind = 'diary' AND state <> 'void'",
                                'A diary already exists for this package and date.')

    @api.depends('due_date', 'state')
    def _overdue(self):
        today = fields.Date.context_today(self)
        for r in self:
            r.overdue = bool(r.state == 'open' and r.due_date and r.due_date < today)

    def _search_overdue(self, operator, value):
        if operator != 'in':
            return NotImplemented
        return [('state', '=', 'open'), ('due_date', '<', fields.Date.context_today(self))]

    @api.constrains('kind', 'diary_date')
    def _diary_date(self):
        if any(r.kind == 'diary' and not r.diary_date for r in self):
            raise ValidationError(self.env._('Enter the diary date.'))

    @api.model_create_multi
    def create(self, vals_list):
        if any(SYSTEM & v.keys() or RESPONSE & v.keys() for v in vals_list) or any(
                'default_%s' % f in self.env.context for f in SYSTEM | RESPONSE):
            raise AccessError(self.env._('Status, numbering and responses are set by the workflow.'))
        records = super().create(vals_list)
        for r in records:
            project = r.project_id.sudo()
            # Touching the project row makes concurrent numbering conflict and retry.
            self.env.cr.execute('UPDATE fieldhub_secure_project SET write_date=write_date WHERE id=%s', [project.id])
            last = self.sudo().search([('project_id', '=', project.id), ('kind', '=', r.kind),
                                       ('id', 'not in', records.ids)], order='number desc', limit=1).number
            number = max([last] + records.filtered(
                lambda x: x.project_id == r.project_id and x.kind == r.kind).mapped('number')) + 1
            super(SiteRecord, r).write({'number': number, 'reference': '%s-%03d' % (PREFIX[r.kind], number)})
            if r.kind == 'inspection' and not r.check_ids:
                self.env['fieldhub.site.check'].create([dict(
                    record_id=r.id, name=c.name, point=c.point, measured=c.measured, criterion=c.criterion)
                    for c in r.template_id.line_ids])
        return records

    def _is_site_admin(self):
        self.ensure_one()
        user = self.env.user
        return (self.env.su or user.has_group('fieldhub_access.group_master')
                or (user.has_group('fieldhub_access.group_company_admin')
                    and user in self.sudo().workspace_id.admin_ids
                    and self.sudo().workspace_id.company_id in self.env.companies))

    def _check_workspace(self):
        for rec in self:
            if rec._is_site_admin():
                super(SiteRecord, rec)._check_workspace()
                continue
            # _current() already rejects disabled or expired workspaces and grants.
            if (not self.env.user.has_group('fieldhub_access.group_field_user')
                    or rec.sudo().package_id not in self.env['fieldhub.membership']._current().package_ids):
                raise AccessError(self.env._('This work package is not assigned to you.'))

    def _need_admin(self):
        if not all(r._is_site_admin() for r in self):
            raise AccessError(self.env._('Only a company administrator can do this.'))

    def write(self, vals):
        if SYSTEM & vals.keys() or {'kind', 'package_id'} & vals.keys():
            raise AccessError(self.env._('Use the workflow buttons. Type and package are permanent.'))
        for r in self:
            allowed = {'draft': set(vals) - (RESPONSE - {'check_ids'}), 'open': RESPONSE}.get(r.state, set())
            if set(vals) - allowed:
                raise AccessError(self.env._('Issued entries are locked. Only the response can be recorded.'))
        return super().write(vals)

    def _move(self, sources, target, **extra):
        self.check_access('write')
        self._check_workspace()
        if any(r.state not in sources for r in self):
            raise ValidationError(self.env._('This step is not available from the current status.'))
        return super(SiteRecord, self).write(dict(extra, state=target))

    def action_issue(self):
        if any(r.kind == 'permit' and not (r.permit_type and r.valid_from and r.due_date
                                           and r.valid_from <= r.due_date) for r in self):
            raise ValidationError(self.env._('Enter the permit type and a valid date range.'))
        if any(r.kind == 'inspection' and not r.check_ids for r in self):
            raise ValidationError(self.env._('Choose a test plan or add checks.'))
        return self._move(('draft',), 'open', issued_on=fields.Date.context_today(self))

    def action_answer(self):
        # Submittal and variation outcomes are approvals.
        self.filtered(lambda x: x.kind in ('submittal', 'variation', 'permit'))._need_admin()
        for r in self:
            if r.kind in ('submittal', 'variation', 'permit') and not r.outcome:
                raise ValidationError(self.env._('Select the review outcome.'))
            if r.kind in ('rfi', 'snag') and not (r.response or '').strip():
                raise ValidationError(self.env._('Record the response or rectification.'))
        inspections = self.filtered(lambda r: r.kind == 'inspection')
        for r in inspections:
            if any(not c.result or (c.measured and c.result != 'na' and not c.reading) for c in r.check_ids):
                raise ValidationError(self.env._('Record every result and reading.'))
        self._move(('open',), 'answered')
        for r in inspections:
            failed = r.check_ids.filtered(lambda c: c.result == 'fail')
            super(SiteRecord, r).write({'outcome': 'rejected' if failed else 'approved'})
            self.create([dict(kind='snag', package_id=r.package_id.id, trade=r.trade, location=r.location,
                              name=('%s: %s' % (r.reference, c.name))) for c in failed])
        return True

    def action_reopen(self):
        self._need_admin()
        if any(r.kind == 'inspection' for r in self):
            raise ValidationError(self.env._('Raise a new inspection for a re-test.'))
        return self._move(('answered',), 'open')

    def action_close(self):
        self._need_admin()
        # A diary needs no response, so it closes straight from open.
        if any(r.state == 'open' and r.kind != 'diary' for r in self):
            raise ValidationError(self.env._('Answer the entry before closing it.'))
        return self._move(('open', 'answered'), 'closed', closed_on=fields.Date.context_today(self))

    def action_void(self):
        self._need_admin()
        return self._move(('draft', 'open', 'answered'), 'void')


POINTS = [('check', 'Check'), ('witness', 'Witness point'), ('hold', 'Hold point')]


class Template(models.Model):
    _name = 'fieldhub.itp.template'
    _description = 'Inspection and test plan'
    name = fields.Char(required=True)
    trade = fields.Selection(TRADES, required=True)
    line_ids = fields.One2many('fieldhub.itp.line', 'template_id', copy=True)
    active = fields.Boolean(default=True)


class TemplateLine(models.Model):
    _name = 'fieldhub.itp.line'
    _description = 'Test plan check'
    template_id = fields.Many2one('fieldhub.itp.template', required=True, ondelete='cascade')
    name = fields.Char(required=True)
    point = fields.Selection(POINTS, required=True, default='check')
    measured = fields.Boolean(string='Reading required')
    criterion = fields.Char(string='Acceptance criterion', help='Take the value from the project specification.')


class Check(models.Model):
    _name = 'fieldhub.site.check'
    _description = 'Inspection result'
    record_id = fields.Many2one('fieldhub.site.record', required=True, ondelete='cascade', index=True)
    name = fields.Char(required=True)
    point = fields.Selection(POINTS, required=True, default='check')
    measured = fields.Boolean(string='Reading required')
    criterion = fields.Char(string='Acceptance criterion')
    reading = fields.Char()
    result = fields.Selection([('pass', 'Pass'), ('fail', 'Fail'), ('na', 'N/A')])

    def _guard(self, keys=None):
        for c in self:
            state = c.record_id.state
            if state == 'draft' and not (keys and keys & {'reading', 'result', 'record_id'}):
                continue
            if state == 'open' and keys and keys <= {'reading', 'result', 'criterion'}:
                continue
            raise AccessError(self.env._('Checks are fixed once issued; record results while open.'))

    @api.model_create_multi
    def create(self, vals_list):
        checks = super().create(vals_list)
        if any(v.get('result') or v.get('reading') for v in vals_list):
            raise AccessError(self.env._('Record results after the inspection is issued.'))
        checks._guard()
        return checks

    def write(self, vals):
        self._guard(set(vals))
        return super().write(vals)

    def unlink(self):
        self._guard()
        return super().unlink()
