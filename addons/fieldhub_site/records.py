# SPDX-License-Identifier: LGPL-3.0-or-later
from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError

KINDS = [('rfi', 'RFI'), ('submittal', 'Submittal'), ('snag', 'Snag'),
         ('variation', 'Variation'), ('diary', 'Site diary')]
PREFIX = {'rfi': 'RFI', 'submittal': 'SUB', 'snag': 'SNG', 'variation': 'VO', 'diary': 'SD'}
STATES = [('draft', 'Draft'), ('open', 'Open'), ('answered', 'Answered'),
          ('closed', 'Closed'), ('void', 'Void')]
OUTCOMES = [('approved', 'Approved'), ('comments', 'Approved with comments'),
            ('revise', 'Revise and resubmit'), ('rejected', 'Rejected')]
DISCIPLINES = [('civil', 'Civil / Structural'), ('arch', 'Architectural'), ('mech', 'Mechanical / HVAC'),
               ('elec', 'Electrical'), ('plumb', 'Plumbing / Drainage'), ('fire', 'Fire protection'),
               ('elv', 'ELV / Controls')]
RESPONSE = {'response', 'outcome'}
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
    discipline = fields.Selection(DISCIPLINES, required=True, default='mech')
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
            raise ValidationError('Enter the diary date.')

    @api.model_create_multi
    def create(self, vals_list):
        if any(SYSTEM & v.keys() or RESPONSE & v.keys() for v in vals_list) or any(
                'default_%s' % f in self.env.context for f in SYSTEM | RESPONSE):
            raise AccessError('Status, numbering and responses are set by the workflow.')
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
        return records

    def write(self, vals):
        if SYSTEM & vals.keys() or {'kind', 'package_id'} & vals.keys():
            raise AccessError('Use the workflow buttons. Type and package are permanent.')
        for r in self:
            allowed = {'draft': set(vals) - RESPONSE, 'open': RESPONSE}.get(r.state, set())
            if set(vals) - allowed:
                raise AccessError('Issued entries are locked. Only the response can be recorded.')
        return super().write(vals)

    def _move(self, sources, target, **extra):
        self.check_access('write')
        self._check_workspace()
        if any(r.state not in sources for r in self):
            raise ValidationError('This step is not available from the current status.')
        return super(SiteRecord, self).write(dict(extra, state=target))

    def action_issue(self):
        return self._move(('draft',), 'open', issued_on=fields.Date.context_today(self))

    def action_answer(self):
        for r in self:
            if r.kind in ('submittal', 'variation') and not r.outcome:
                raise ValidationError('Select the review outcome.')
            if r.kind in ('rfi', 'snag') and not (r.response or '').strip():
                raise ValidationError('Record the response or rectification.')
        return self._move(('open',), 'answered')

    def action_reopen(self):
        return self._move(('answered',), 'open')

    def action_close(self):
        # A diary needs no response, so it closes straight from open.
        if any(r.state == 'open' and r.kind != 'diary' for r in self):
            raise ValidationError('Answer the entry before closing it.')
        return self._move(('open', 'answered'), 'closed', closed_on=fields.Date.context_today(self))

    def action_void(self):
        return self._move(('draft', 'open', 'answered'), 'void')
