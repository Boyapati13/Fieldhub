from datetime import datetime, time, timedelta

from odoo import api, fields, models
from odoo.tools.misc import format_date


class Dashboard(models.AbstractModel):
    _name = 'fieldhub.dashboard'
    _description = 'FieldHub dashboard'

    @api.model
    def get_data(self):
        """Figures for the signed-in user only: every query runs with their own access."""
        env = self.env
        today = fields.Date.context_today(self)
        may = lambda model: env[model].has_access('read')
        cards = []

        def card(key, label, model, domain, tone='navy'):
            if may(model):
                cards.append({'key': key, 'label': label, 'value': env[model].search_count(domain),
                              'model': model, 'domain': domain, 'tone': tone})

        projects = [('mep_boq_ids', '!=', False)]
        card('projects', env._('Projects with a BOQ'), 'project.project', projects)
        card('overdue', env._('Overdue site items'), 'fieldhub.site.record',
             [('state', '=', 'open'), ('due_date', '<', fields.Date.to_string(today))], 'red')
        card('rfi', env._('Open RFIs'), 'fieldhub.site.record',
             [('kind', '=', 'rfi'), ('state', 'in', ['open', 'answered'])], 'orange')
        card('material', env._('Material requests in progress'), 'mep.material.request',
             [('state', 'not in', ['draft', 'signed', 'cancelled'])])
        start = datetime.combine(today, time.min)
        card('shifts', env._('Shifts today'), 'fieldhub.shift',
             [('state', '!=', 'cancelled'), ('start_at', '>=', fields.Datetime.to_string(start)),
              ('start_at', '<', fields.Datetime.to_string(start + timedelta(days=1)))])
        card('claims', env._('Claims to certify'), 'mep.ra.bill', [('state', '=', 'submitted')], 'orange')

        kinds = []
        if may('fieldhub.site.record'):
            labels = dict(env['fieldhub.site.record']._fields['kind']._description_selection(env))
            rows = env['fieldhub.site.record']._read_group(
                [('state', 'in', ['open', 'answered'])], ['kind'], ['__count'])
            top = max((count for _kind, count in rows), default=1)
            kinds = [{'kind': k, 'label': labels.get(k, k), 'count': c, 'width': round(100 * c / top)}
                     for k, c in sorted(rows, key=lambda r: -r[1])]

        progress = []
        if may('project.project') and may('mep.boq.line'):
            for p in env['project.project'].search(projects, limit=8, order='id desc'):
                progress.append({'id': p.id, 'name': p.name, 'client': p.partner_id.display_name or '',
                                 'percent': min(round(p.mep_progress), 100), 'value': round(p.mep_contract_value),
                                 'currency': (p.company_id or env.company).currency_id.name})

        logs = []
        if may('mep.site.capture'):
            for log in env['mep.site.capture'].search([('state', '=', 'posted')], limit=6):
                logs.append({'id': log.id, 'project': log.project_id.sudo().name,
                             'date': fields.Date.to_string(log.capture_date), 'workers': log.workers,
                             'note': (log.delays or log.note or '')[:90], 'delayed': bool(log.delays)})

        attention, donut, week = [], [], []
        if may('fieldhub.site.record'):
            late = env['fieldhub.site.record'].search(
                [('state', '=', 'open'), ('due_date', '<', fields.Date.to_string(today))], limit=6, order='due_date')
            attention = [{'id': r.id, 'ref': r.reference, 'name': r.name, 'days': (today - r.due_date).days,
                          'project': r.project_id.sudo().name} for r in late]
            total, turned = sum(k['count'] for k in kinds), 0
            colours = ['#f47b1f', '#15294d', '#2f7dd1', '#2e9e6b', '#c03434', '#8a63d2', '#c99a1a', '#5b6478']
            for index, kind in enumerate(kinds):
                share = 100 * kind['count'] / total
                donut.append(dict(kind, colour=colours[index % len(colours)], dash='%.2f %.2f' % (share, 100 - share),
                                  offset='%.2f' % (25 - turned)))
                turned += share
        if may('mep.site.capture'):
            days = [today - timedelta(days=n) for n in range(6, -1, -1)]
            found = env['mep.site.capture'].search([('state', '=', 'posted'), ('capture_date', '>=', days[0])])
            totals = {d: sum(found.filtered(lambda c: c.capture_date == d).mapped('workers')) for d in days}
            top = max(totals.values()) or 1
            week = [{'day': fields.Date.to_string(d), 'label': format_date(env, d, date_format='EEE'),
                     'workers': totals[d], 'height': round(100 * totals[d] / top)} for d in days]

        actions = []
        if env['mep.project.setup'].has_access('create'):
            actions.append({'label': env._('New project'), 'action': 'fieldhub_mep_field_finance.action_setup'})
        if env['mep.site.capture'].has_access('create'):
            actions.append({'label': env._('New daily log'), 'action': 'fieldhub_mep_field_finance.mep_site_capture_action'})
        if env['mep.material.request'].has_access('create'):
            actions.append({'label': env._('Material requests'), 'action': 'fieldhub_mep_field_finance.action_requests'})
        return {'today': format_date(env, today, date_format='EEEE d MMMM'), 'attention': attention, 'donut': donut,
                'week': week, 'total_open': sum(k['count'] for k in kinds), 'name': env.user.name, 'cards': cards, 'kinds': kinds, 'projects': progress, 'logs': logs,
                'actions': actions}
