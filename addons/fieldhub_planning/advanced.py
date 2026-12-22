# SPDX-License-Identifier: LGPL-3.0-or-later
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from psycopg2 import IntegrityError

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.addons.fieldhub_access.models.policy import TRADES

UTC = ZoneInfo('UTC')
CERTIFICATES = [('induction', 'Site induction'), ('height', 'Working at height'), ('hot_work', 'Hot work'),
                ('confined', 'Confined space'), ('electrical', 'Electrical authorisation'),
                ('lifting', 'Lifting / plant operator')]
RECUR = [('none', 'Does not repeat'), ('1', 'Daily'), ('7', 'Weekly'), ('14', 'Fortnightly')]


def add_days(env, moment, days):
    """Move a UTC datetime by local days, keeping the clock time across daylight saving."""
    local = moment.replace(tzinfo=UTC).astimezone(ZoneInfo(env.user.tz or 'UTC'))
    return (local + timedelta(days=days)).astimezone(UTC).replace(tzinfo=None)


class Certificate(models.Model):
    _name = 'fieldhub.certificate'
    _inherit = 'fieldhub.scoped'
    _description = 'Worker certificate'
    workspace_id = fields.Many2one('fieldhub.workspace', required=True, ondelete='restrict')
    user_id = fields.Many2one('res.users', required=True, string='Worker')
    name = fields.Selection(CERTIFICATES, required=True, string='Certificate')
    expiry = fields.Date(required=True)
    reference = fields.Char()


class Template(models.Model):
    _inherit = 'fieldhub.shift.template'
    start_hour = fields.Float('Usual start', default=7)
    trade = fields.Selection(TRADES)
    site = fields.Char()
    required_certificate = fields.Selection(CERTIFICATES)


class Shift(models.Model):
    _inherit = 'fieldhub.shift'
    trade = fields.Selection(TRADES)
    required_certificate = fields.Selection(CERTIFICATES)
    recur = fields.Selection(RECUR, string='Repeats', default='none', required=True, copy=False)
    recur_until = fields.Date(copy=False)
    series_id = fields.Many2one('fieldhub.shift', readonly=True, copy=False, ondelete='set null', index=True)
    occurrence = fields.Integer(readonly=True, copy=False)
    copied_from_id = fields.Many2one('fieldhub.shift', readonly=True, copy=False, ondelete='set null')
    _occurrence = models.Constraint('UNIQUE(series_id, occurrence)', 'Occurrence already created.')

    @api.onchange('pattern_id', 'start_at')
    def _apply_template_details(self):
        pattern = self.pattern_id
        if not pattern:
            return
        for name in ('trade', 'site', 'required_certificate'):
            if pattern[name]:
                self[name] = pattern[name]

    def _available(self, grant):
        if not super()._available(grant):
            return False
        return not self.required_certificate or bool(self.env['fieldhub.certificate'].sudo().search_count([
            ('workspace_id', '=', self.sudo().workspace_id.id), ('user_id', '=', grant.user_id.id),
            ('name', '=', self.required_certificate), ('expiry', '>=', self.end_at.date())]))

    @api.constrains('required_certificate')
    def _certificate(self):
        self._validate_shift()

    def _clone(self, days, extra):
        """Draft copy. Keep the person when free and certified, otherwise leave it open."""
        self.ensure_one()
        start = add_days(self.env, self.start_at, days)
        values = dict(extra, start_at=start, end_at=start + (self.end_at - self.start_at), state='draft',
                      worked=0, billable=0)
        for member in ([self.member_id.id, False] if self.member_id else [False]):
            try:
                with self.env.cr.savepoint():
                    return self.copy(dict(values, member_id=member))
            except (ValidationError, IntegrityError):
                if not member:
                    raise

    @api.model
    def _copy_week(self):
        zone = ZoneInfo(self.env.user.tz or 'UTC')
        today = datetime.now(zone).date()
        monday = datetime.combine(today - timedelta(days=today.weekday()), time.min, tzinfo=zone)
        limit = lambda d: d.astimezone(UTC).replace(tzinfo=None)
        source = self.search([('start_at', '>=', limit(monday - timedelta(days=7))), ('start_at', '<', limit(monday)),
                              ('state', '!=', 'cancelled'), ('series_id', '=', False), ('recur', '=', 'none')])
        source.check_access('write')
        done = self.search([('copied_from_id', 'in', source.ids)]).mapped('copied_from_id')
        copied = skipped = 0
        for shift in source - done:
            try:
                shift._clone(7, {'copied_from_id': shift.id})
                copied += 1
            except (ValidationError, IntegrityError, AccessError):
                skipped += 1
        return copied, skipped

    def action_copy_week(self):
        copied, skipped = self._copy_week()
        return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
            'title': self.env._('Last week copied'),
            'message': self.env._('%(copied)s draft shifts created, %(skipped)s skipped.',
                                  copied=copied, skipped=skipped)}}

    def action_generate(self, weeks=6):
        horizon = fields.Datetime.now() + timedelta(weeks=weeks)
        for master in self.filtered(lambda s: s.recur != 'none' and s.state != 'cancelled'):
            made = set(self.sudo().search([('series_id', '=', master.id)]).mapped('occurrence'))
            for n in range(1, 1000):
                start = add_days(self.env, master.start_at, n * int(master.recur))
                if start > horizon or (master.recur_until and start.date() > master.recur_until):
                    break
                if n in made or start <= fields.Datetime.now():
                    continue
                try:
                    master._clone(n * int(master.recur), {'series_id': master.id, 'occurrence': n})
                except (ValidationError, IntegrityError, AccessError):
                    continue
        return True

    @api.model
    def _cron_recurrence(self):
        for master in self.search([('recur', '!=', 'none'), ('state', '!=', 'cancelled')]):
            zone = master.sudo().create_uid.tz or 'UTC'
            master.with_context(tz=zone).with_user(master.create_uid).sudo().action_generate()

    def _pull_timesheets(self, keys):
        """Split each worker's daily project timesheets across that day's shifts."""
        for user_id, project_id, day in keys:
            user = self.env['res.users'].sudo().browse(user_id)
            zone = ZoneInfo(user.tz or 'UTC')
            start = datetime.combine(day, time.min, tzinfo=zone).astimezone(UTC).replace(tzinfo=None)
            shifts = self.sudo().search([('worker_id', '=', user_id), ('project_id.native_id', '=', project_id),
                                         ('state', '!=', 'cancelled'), ('start_at', '>=', start),
                                         ('start_at', '<', start + timedelta(days=1))])
            if not shifts:
                continue
            lines = self.env['account.analytic.line'].sudo().search(
                [('user_id', '=', user_id), ('project_id', '=', project_id), ('date', '=', day)])
            worked = max(sum(lines.mapped('unit_amount')), 0)
            billable = min(max(sum(lines.filtered('so_line').mapped('unit_amount')), 0), worked)
            total = sum(shifts.mapped('hours'))
            for shift in shifts:
                share = shift.hours / total
                try:
                    shift.write({'worked': worked * share, 'billable': billable * share})
                except AccessError:
                    continue  # expired or disabled workspace: keep its history


class Timesheet(models.Model):
    _inherit = 'account.analytic.line'

    def _shift_keys(self):
        return {(l.user_id.id, l.project_id.id, l.date) for l in self.sudo() if l.project_id and l.user_id}

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        self.env['fieldhub.shift']._pull_timesheets(lines._shift_keys())
        return lines

    def write(self, vals):
        before = self._shift_keys()
        result = super().write(vals)
        if {'unit_amount', 'date', 'project_id', 'user_id', 'employee_id', 'so_line'} & vals.keys():
            self.env['fieldhub.shift']._pull_timesheets(before | self._shift_keys())
        return result

    def unlink(self):
        keys = self._shift_keys()
        result = super().unlink()
        self.env['fieldhub.shift']._pull_timesheets(keys)
        return result
