from datetime import datetime, time, timedelta

from odoo import api, fields, models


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

        actions = []
        if env['mep.project.setup'].has_access('create'):
            actions.append({'label': env._('New project'), 'action': 'fieldhub_mep_field_finance.action_setup'})
        if env['mep.site.capture'].has_access('create'):
            actions.append({'label': env._('New daily log'), 'action': 'fieldhub_mep_field_finance.mep_site_capture_action'})
        if env['mep.material.request'].has_access('create'):
            actions.append({'label': env._('Material requests'), 'action': 'fieldhub_mep_field_finance.action_requests'})
        return {'name': env.user.name, 'cards': cards, 'kinds': kinds, 'projects': progress, 'logs': logs,
                'actions': actions}
