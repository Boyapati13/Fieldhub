from datetime import timedelta

from odoo import api, fields, models
from odoo.tools.misc import format_date, formatLang

OPEN = ['open', 'answered']


class Dashboard(models.AbstractModel):
    _name = 'fieldhub.dashboard'
    _description = 'FieldHub dashboard'

    @api.model
    def get_data(self, project_id=False):
        """Figures for the signed-in user only: every query runs with their own access."""
        env, company = self.env, self.env.company
        today = fields.Date.context_today(self)
        may = lambda model: env[model].has_access('read')
        symbol, after = company.currency_id.symbol, company.currency_id.position == 'after'

        def money(amount):
            number = formatLang(env, round(amount), digits=0)
            return '%s %s' % ((number, symbol) if after else (symbol, number))


        # Money is only added up within the current company, so currencies never mix.
        prices = env.user.has_group('fieldhub_mep_field_finance.group_mep_field_approver') \
            or env.user.has_group('project.group_project_manager')
        projects = env['project.project']
        if may('project.project'):
            domain = [('company_id', '=', company.id)]
            if prices and may('mep.boq.line') and may('fieldhub.site.record'):
                linked = env['fieldhub.site.record'].search([]).project_id.sudo().native_id
                domain += ['|', ('mep_boq_ids', '!=', False), ('id', 'in', linked.ids)]
            elif prices and may('mep.boq.line'):
                domain += [('mep_boq_ids', '!=', False)]
            projects = projects.search(domain, order='name')
        options = [{'id': p.id, 'name': p.name} for p in projects]
        chosen = projects.filtered(lambda p: p.id == project_id)
        scope = chosen or projects
        picked = lambda path: [(path, 'in', chosen.ids)] if chosen else []

        cards = []

        def card(key, label, model, domain, urgent=False):
            if may(model):
                count = env[model].search_count(domain)
                cards.append({'key': key, 'label': label, 'value': count, 'model': model, 'domain': domain,
                              'urgent': urgent and bool(count)})

        of_record = picked('project_id.native_id')
        late = [('state', '=', 'open'), ('due_date', '<', fields.Date.to_string(today))]
        card('overdue', env._('Overdue site items'), 'fieldhub.site.record', late + of_record, True)
        card('rfi', env._('Open RFIs'), 'fieldhub.site.record',
             [('kind', '=', 'rfi'), ('state', 'in', OPEN)] + of_record)
        card('snag', env._('Open snags'), 'fieldhub.site.record',
             [('kind', '=', 'snag'), ('state', 'in', OPEN)] + of_record)
        card('material', env._('Material requests'), 'mep.material.request',
             [('state', 'not in', ['draft', 'signed', 'cancelled'])] + picked('project_id'))
        card('claims', env._('Claims to certify'), 'mep.ra.bill',
             [('state', '=', 'submitted')] + picked('project_id'), True)

        position, totals = self._position(scope, may, money)
        approvals, risks, upcoming = [], [], []

        def item(model, record, title, detail, note, urgent=False):
            return {'key': '%s-%s' % (model, record.id), 'model': model, 'id': record.id, 'title': title,
                    'detail': detail, 'note': note, 'urgent': urgent}

        if may('fieldhub.site.record'):
            Record = env['fieldhub.site.record']
            kinds = dict(Record._fields['kind']._description_selection(env))
            where = lambda r: '%s · %s' % (r.reference, r.project_id.sudo().name)
            for r in Record.search([('kind', 'in', ['submittal', 'variation', 'permit']), ('state', '=', 'open')]
                                   + of_record, order='issued_on, id', limit=8):
                waited = (today - (r.issued_on or today)).days
                approvals.append(item(r._name, r, r.name, where(r), env._('%(days)s d waiting', days=waited), waited > 7))
            for r in Record.search([('kind', 'in', ['rfi', 'snag']), ('state', '=', 'open'), ('due_date', '<', today)]
                                   + of_record, order='due_date', limit=8):
                risks.append(item(r._name, r, r.name, where(r), env._('%(days)s d late', days=(today - r.due_date).days), True))
            for r in Record.search([('state', '=', 'open'), ('due_date', '>=', today),
                                    ('due_date', '<=', today + timedelta(days=14))] + of_record, order='due_date', limit=8):
                upcoming.append(dict(item(r._name, r, r.name, '%s · %s' % (kinds.get(r.kind), where(r)),
                                          format_date(env, r.due_date, date_format='d MMM')), on=r.due_date))
        if may('mep.ra.bill'):
            for bill in env['mep.ra.bill'].search([('state', '=', 'submitted')] + picked('project_id'), limit=8):
                waited = (today - bill.create_date.date()).days
                approvals.append(item(bill._name, bill, env._('Progress claim %s', money(bill.net_payable)),
                                      bill.project_id.sudo().name, env._('%(days)s d waiting', days=waited), waited > 7))
        if may('mep.site.capture'):
            for log in env['mep.site.capture'].search(
                    [('state', '=', 'posted'), ('delays', '!=', False),
                     ('capture_date', '>=', today - timedelta(days=7))] + picked('project_id'), limit=5):
                risks.append(item(log._name, log, log.delays[:80], log.project_id.sudo().name,
                                  format_date(env, log.capture_date, date_format='d MMM')))
        if may('project.task'):
            for task in env['project.task'].search(
                    [('project_id', 'in', scope.ids), ('is_closed', '=', False),
                     ('date_deadline', '>=', fields.Datetime.to_datetime(today)),
                     ('date_deadline', '<', fields.Datetime.to_datetime(today + timedelta(days=15)))],
                    order='date_deadline', limit=8):
                due = task.date_deadline.date()
                upcoming.append(dict(item(task._name, task, task.name, env._('Task · %s', task.project_id.name),
                                          format_date(env, due, date_format='d MMM')), on=due))
        if may('fieldhub.certificate'):
            for cert in env['fieldhub.certificate'].search(
                    [('expiry', '>=', today), ('expiry', '<=', today + timedelta(days=14))], order='expiry', limit=5):
                label = dict(cert._fields['name']._description_selection(env)).get(cert.name)
                upcoming.append(dict(item(cert._name, cert, env._('%s expires', label), cert.user_id.name,
                                          format_date(env, cert.expiry, date_format='d MMM')), on=cert.expiry))
        upcoming = sorted(upcoming, key=lambda u: u.pop('on'))[:8]

        actions = []
        if env['mep.project.setup'].has_access('create'):
            actions.append({'label': env._('New project'), 'action': 'fieldhub_mep_field_finance.action_setup'})
        if env['mep.site.capture'].has_access('create'):
            actions.append({'label': env._('Daily log'), 'action': 'fieldhub_mep_field_finance.mep_site_capture_action'})
        return {'today': format_date(env, today, date_format='EEEE d MMMM y'), 'options': options,
                'selected': chosen.id or 0, 'cards': cards, 'position': position, 'totals': totals,
                'approvals': approvals, 'risks': risks, 'upcoming': upcoming, 'actions': actions}

    def _position(self, projects, may, money):
        """Money per project. A column is None when this user may not see it."""
        env = self.env
        if not (may('mep.boq.line') and (env.user.has_group('fieldhub_mep_field_finance.group_mep_field_approver')
                                        or env.user.has_group('project.group_project_manager'))):
            return [], {}
        finance = env.user.has_group('fieldhub_mep_field_finance.group_mep_finance')
        rows, sums = [], dict.fromkeys(['contract', 'variations', 'installed', 'certified', 'cost', 'margin',
                                        'retention'], 0.0)
        for p in projects:
            lines = env['mep.boq.line'].search([('project_id', '=', p.id)])
            row = {'contract': sum(lines.mapped('contract_amount')),
                   'installed': sum(l.qty_installed * l.unit_rate for l in lines),
                   'certified': sum(l.contract_amount * l.certified_percent / 100 for l in lines)}
            row['variations'] = sum(env['fieldhub.site.record'].search(
                [('project_id.native_id', '=', p.id), ('kind', '=', 'variation'), ('mep_boq_line_id', '!=', False)]
            ).mep_boq_line_id.mapped('contract_amount')) if may('fieldhub.site.record') else None
            # Totals of cost need every analytic line, so only finance users get them.
            account = p.sudo().account_id
            row['cost'] = -sum(a for a in env['account.analytic.line'].sudo().search(
                [('account_id', '=', account.id)]).mapped('amount') if a < 0) if finance and account else (
                0.0 if finance else None)
            row['margin'] = row['installed'] - row['cost'] if finance else None
            row['retention'] = sum(env['mep.retention.ledger'].search(
                [('project_id', '=', p.id)]).mapped('retention_balance')) if may('mep.retention.ledger') else None
            for key in sums:
                sums[key] += row[key] or 0
            percent = min(round(100 * row['installed'] / row['contract']), 100) if row['contract'] else 0
            rows.append(dict({k: (None if v is None else money(v)) for k, v in row.items()},
                             id=p.id, name=p.name, client=p.partner_id.display_name or '', percent=percent,
                             loss=bool(row['margin'] is not None and row['margin'] < 0)))
        seen = lambda key: rows and rows[0][key] is not None
        return rows, {k: money(v) if seen(k) else None for k, v in sums.items()}
