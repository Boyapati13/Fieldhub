"""Permission-scoped workspace. Domains always run as the signed-in user."""
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError


GROUPS = {
    'admin': 'base.group_system', 'owner': 'fieldhub_access.group_master',
    'sales': 'sales_team.group_sale_salesman', 'sales_manager': 'sales_team.group_sale_manager',
    'finance': 'account.group_account_invoice', 'controller': 'account.group_account_manager',
    'buyer': 'purchase.group_purchase_user', 'procurement': 'purchase.group_purchase_manager',
    'stock': 'stock.group_stock_user', 'warehouse': 'stock.group_stock_manager',
    'projects': 'project.group_project_user', 'pm': 'project.group_project_manager',
    'people': 'hr.group_hr_manager', 'leave': 'hr_holidays.group_hr_holidays_user',
    'factory': 'mrp.group_mrp_user', 'hiring': 'hr_recruitment.group_hr_recruitment_user',
    'site': 'fieldhub_mep_field_finance.group_mep_field_user',
    'certify': 'fieldhub_mep_field_finance.group_mep_field_approver',
    'billing': 'fieldhub_mep_field_finance.group_mep_finance',
}
TARGETS = [
    ('Contact', 'res.partner', '', {}), ('Product', 'product.product', 'stock sales buyer', {}),
    ('Opportunity', 'crm.lead', 'sales', {'default_type': 'opportunity'}),
    ('Quotation', 'sale.order', 'sales', {}), ('Purchase order', 'purchase.order', 'buyer', {}),
    ('Invoice', 'account.move', 'finance', {'default_move_type': 'out_invoice'}),
    ('Vendor bill', 'account.move', 'finance', {'default_move_type': 'in_invoice'}),
    ('Task', 'project.task', 'projects', {}), ('Ticket', 'project.task', 'projects', {'default_fh_ticket': True}),
    ('Material request', 'mep.material.request', 'site stock', {}),
    ('Project', 'project.project', 'projects', {}), ('Employee', 'hr.employee', 'people', {}),
    ('Transfer', 'stock.picking', 'stock', {}), ('Manufacturing order', 'mrp.production', 'factory', {}),
]
OWNERS = {
    'sale.report': 'user_id', 'project.task': 'user_ids', 'crm.lead': 'user_id', 'sale.order': 'user_id',
    'purchase.order': 'user_id', 'account.move': 'invoice_user_id',
    'mep.material.request': 'requested_by', 'stock.picking': 'user_id',
    'mrp.production': 'user_id', 'hr.applicant': 'user_id', 'project.project': 'user_id',
}


class Desk(models.AbstractModel):
    _name = 'fieldhub.desk'
    _description = 'FieldHub daily workspace'

    def _roles(self):
        if not self.env.user.has_group('base.group_user'):
            raise AccessError(self.env._('An internal account is required.'))
        return {key for key, group in GROUPS.items()
                if self.env.ref(group, raise_if_not_found=False) and self.env.user.has_group(group)}

    def _targets(self, roles):
        for label, model, groups, defaults in TARGETS:
            if groups and not roles.intersection(groups.split()):
                continue
            if model in self.env and self.env[model].has_access('read'):
                yield dict(label=label, model=model, defaults=defaults,
                           create=self.env[model].has_access('create'))

    @api.model
    def find(self, query, company_id=None):
        roles = self._roles()
        company = self.env.companies.filtered(lambda c: c.id == (company_id or self.env.company.id))
        if not company:
            raise AccessError(self.env._('Select an active company.'))
        query = str(query).strip()[:90]
        results, seen = [], set()
        if len(query) < 2:
            return []
        for target in self._targets(roles):
            model = target['model']
            if model in seen:
                continue
            seen.add(model)
            try:
                obj = self.env[model].with_company(company)
                domain = [('company_id', 'in', [False, company.id])] if 'company_id' in obj._fields else []
                for rid, name in obj.name_search(query, domain, limit=4):
                    results.append(dict(id=rid, name=name, model=model,
                                        label={'account.move': 'Invoice or bill', 'project.task': 'Task or ticket',
                                               'sale.order': 'Sales'}.get(model, target['label'])))
            except AccessError:
                continue
        return results

    @api.model
    def activity(self, activity_id, operation, version):
        self._roles()
        work = self.env['mail.activity'].search([
            ('id', '=', int(activity_id)), ('user_id', '=', self.env.uid)], limit=1)
        if not work or str(work.write_date) != version:
            raise UserError(self.env._('This activity changed. Refresh your workspace and try again.'))
        self.env[work.res_model].browse(work.res_id).check_access('read')
        work.check_access('write')
        if operation == 'tomorrow':
            work.date_deadline = fields.Date.context_today(self) + timedelta(days=1)
        elif operation == 'done':
            work.action_done()
        else:
            raise UserError(self.env._('Choose a supported activity action.'))
        return True

    @api.model
    def overview(self, options=None):
        roles = self._roles()
        opt = options or {}
        env = self.env
        today = fields.Date.context_today(self)
        tz = ZoneInfo(env.user.tz or 'UTC')
        days = int(opt.get('days') or 30)
        if days not in (7, 30, 90, 365):
            raise UserError(env._('Choose an available period.'))
        company = env.companies.filtered(lambda c: c.id == int(opt.get('company') or env.company.id))
        if not company:
            raise AccessError(env._('Select an active company.'))
        def midnight(day):
            return datetime.combine(day, time.min, tz).astimezone(ZoneInfo('UTC')).replace(tzinfo=None)

        start = midnight(today)
        now = fields.Datetime.now()
        cards, unavailable = [], []
        teams = []
        if 'sales' in roles and env['crm.team'].has_access('read'):
            teams = env['crm.team'].search_read([('company_id', 'in', [False, company.id])], ['name'])
        team = int(opt.get('team') or 0)
        if team and team not in {t['id'] for t in teams}:
            team = 0
        owner = int(opt.get('owner') or 0)
        managers = roles.intersection({'pm', 'sales_manager', 'controller', 'warehouse', 'procurement', 'owner', 'people'})
        users = [dict(id=env.uid, name=env.user.name)]
        if managers:
            users = env['res.users'].search_read([('share', '=', False), ('company_ids', 'in', company.ids)],
                                                  ['name'], limit=200)
        if owner and owner not in {u['id'] for u in users}:
            owner = env.uid

        def add(group, area, title, model, domain, why, step, *, level='work', date=None,
                amount=None, defaults=None, order=None, mine=False, archived=False):
            if group and not roles.intersection(group.split()):
                return
            if model not in env or not env[model].has_access('read'):
                return
            obj = env[model].with_company(company).with_context(active_test=not archived)
            if 'company_id' in obj._fields:
                domain = [*domain, ('company_id', 'in', [company.id, False])]
            field = OWNERS.get(model)
            who = env.uid if mine else owner
            if field and field in obj._fields and who:
                domain = [*domain, (field, 'in', [who])]
            if team and model in ('crm.lead', 'sale.order', 'sale.report'):
                domain = [*domain, ('team_id', '=', team)]
            context = dict(defaults or {}, active_test=not archived, default_company_id=company.id)
            def value(d):
                if amount:
                    return obj._read_group(d, aggregates=[amount + ':sum'])[0][0] or 0
                return obj.search_count(d)
            try:
                previous = None
                if date:
                    def period(offset):
                        end = today + timedelta(days=1 - offset * days)
                        begin = end - timedelta(days=days)
                        if obj._fields[date].type == 'datetime':
                            begin, end = midnight(begin), midnight(end)
                        return [*domain, (date, '>=', begin), (date, '<', end)]
                    previous = value(period(1))
                    domain = period(0)
                count = value(domain)
                if amount and title == 'Vendor balance':
                    count = -count
                records = []
                if count and not date:
                    for rec in obj.search(domain, order=order or 'id desc', limit=4):
                        detail = ''
                        if order:
                            key = order.split()[0]
                            stamp = rec[key]
                            if isinstance(stamp, datetime):
                                stamp = fields.Datetime.context_timestamp(self, stamp).date()
                            detail = str(stamp or '')
                        notes = []
                        if field and field in obj._fields and rec[field]:
                            notes.append(', '.join(rec[field].mapped('display_name')))
                        if model == 'account.move' and rec.state == 'posted':
                            notes.append(f"{rec.amount_residual:,.2f} {rec.currency_id.name}")
                        records.append(dict(id=rec.id, name=rec.display_name, detail=detail, notes=' · '.join(notes)))
                kind = context.get('default_move_type')
                tree = {'in_invoice': 'account.view_in_invoice_bill_tree',
                        'out_invoice': 'account.view_out_invoice_tree'}.get(kind)
                cards.append(dict(listView=env.ref(tree).id if tree else False,
                                  searchView=env.ref('account.view_account_invoice_filter').id if tree else False,
                                  area=area, title=title, model=model, domain=domain, context=context,
                                  why=why, step=step, count=count, previous=previous, records=records,
                                  schedule='activity_ids' in obj._fields and obj.has_access('write'),
                                  amount=bool(amount), level=level, owner=bool(field), dated=bool(date)))
            except AccessError:
                unavailable.append(area)

        open_task = [('is_closed', '=', False), ('fh_ticket', '=', False)]
        ticket = [('fh_ticket', '=', True), ('fh_ticket_state', '!=', 'resolved'), ('is_closed', '=', False)]
        add('projects', 'Projects', 'Overdue tasks', 'project.task', open_task + [('date_deadline', '<', start)],
            'Deadline passed and the task is still open.', 'Review blockers', level='risk', order='date_deadline asc', mine='pm' not in roles)
        add('projects', 'Projects', 'Upcoming deadlines', 'project.task',
            open_task + [('date_deadline', '>=', start), ('date_deadline', '<', midnight(today + timedelta(days=7)))],
            'Due during the next seven days.', 'Check workload', order='date_deadline asc', mine='pm' not in roles)
        add('pm', 'Projects', 'Unassigned tasks', 'project.task', open_task + [('user_ids', '=', False)],
            'No one owns this task.', 'Assign a lead')
        add('projects', 'Support', 'Overdue tickets', 'project.task', ticket + [('date_deadline', '<', now)],
            'The response deadline has passed.', 'Respond to customer', level='risk',
            defaults={'default_fh_ticket': True}, order='date_deadline asc')
        add('projects', 'Support', 'Open tickets', 'project.task', ticket,
            'These requests still need resolution.', 'Triage tickets', defaults={'default_fh_ticket': True})
        add('projects', 'Support', 'Tickets received', 'project.task', [('fh_ticket', '=', True)],
            'New support demand over the selected period.', 'Review demand', date='create_date')
        add('projects', 'Projects', 'Tasks completed', 'project.task', [('state', '=', '1_done')],
            'Done tasks by closing date.', 'Review delivery', date='date_end')
        add('', 'My work', 'My shifts', 'fieldhub.shift',
            [('workspace_id.company_id', '=', company.id), ('worker_id', '=', env.uid),
             ('state', '=', 'published'), ('end_at', '>=', now), ('start_at', '<', midnight(today + timedelta(days=7)))],
            'Published shifts for you in the next seven days.', 'Check schedule', order='start_at asc')
        add('pm billing owner', 'Projects', 'Project margins', 'fieldhub.secure.project',
            [('workspace_id.company_id', '=', company.id)], 'Compare budget, actual cost and margin variance on each project.',
            'Review budgets')
        add('sales', 'Sales', 'Sales value', 'sale.report', [('state', '=', 'sale')],
            'Confirmed sales, excluding tax, in company currency.', 'Review customers', date='date', amount='price_subtotal')
        add('sales', 'Sales', 'Stalled opportunities', 'crm.lead',
            [('type', '=', 'opportunity'), ('won_status', '=', 'pending'), ('write_date', '<', now - timedelta(days=14))],
            'No update for at least 14 days.', 'Plan a follow-up', level='risk', order='write_date asc')
        add('sales', 'Sales', 'Open quotations', 'sale.order', [('state', 'in', ['draft', 'sent'])],
            'These quotes have not been confirmed.', 'Review and follow up', order='date_order asc')
        for status in ('won', 'lost'):
            add('sales', 'Sales', 'Opportunities ' + status, 'crm.lead',
                [('type', '=', 'opportunity'), ('won_status', '=', status)],
                'Based on the closing date, including archived opportunities.', 'Review outcomes',
                date='date_closed', archived=True)
        add('sales', 'Sales', 'Confirmed orders', 'sale.order', [('state', '=', 'sale')],
            'Sales orders by confirmation date.', 'Review sales', date='date_order')
        posted = [('state', '=', 'posted')]
        invoices = posted + [('move_type', '=', 'out_invoice'), ('amount_residual', '>', 0)]
        bills = posted + [('move_type', '=', 'in_invoice'), ('amount_residual', '>', 0)]
        add('finance', 'Finance', 'Overdue invoices', 'account.move', invoices + [('invoice_date_due', '<', today)],
            'Payment is overdue and a balance remains.', 'Schedule follow-up', level='risk',
            defaults={'default_move_type': 'out_invoice'}, order='invoice_date_due asc')
        add('finance', 'Finance', 'Over 30 days late', 'account.move',
            invoices + [('invoice_date_due', '<', today - timedelta(days=30))],
            'More than 30 days overdue. Check disputes and previous reminders before contacting the customer.',
            'Review aged debt', level='risk', defaults={'default_move_type': 'out_invoice'}, order='invoice_date_due asc')
        add('finance', 'Finance', 'Bills due this week', 'account.move',
            bills + [('invoice_date_due', '>=', today), ('invoice_date_due', '<', today + timedelta(days=7))],
            'These open supplier balances fall due in the next seven days.', 'Plan cash needs',
            defaults={'default_move_type': 'in_invoice'}, order='invoice_date_due asc')
        add('controller', 'Finance', 'Unreconciled transactions', 'account.bank.statement.line',
            [('is_reconciled', '=', False)], 'These bank transactions still need to be matched.',
            'Check matching entries')
        for label, kind in [('Draft invoices', 'out_invoice'), ('Draft bills', 'in_invoice')]:
            add('finance', 'Finance', label, 'account.move', [('state', '=', 'draft'), ('move_type', '=', kind)],
                'Check the partner, lines, taxes and supporting documents before posting.', 'Review drafts',
                defaults={'default_move_type': kind}, order='create_date asc')
        add('finance', 'Finance', 'Customer balance', 'account.move', invoices,
            'Unpaid posted customer invoices before unapplied credits.', 'Review balances', amount='amount_residual_signed',
            defaults={'default_move_type': 'out_invoice'})
        add('finance', 'Finance', 'Vendor balance', 'account.move', bills,
            'Unpaid posted supplier bills before unapplied credits.', 'Plan payments', amount='amount_residual_signed',
            defaults={'default_move_type': 'in_invoice'})
        add('finance', 'Finance', 'Net invoiced', 'account.move', posted + [('move_type', 'in', ['out_invoice', 'out_refund'])],
            'Posted invoices less credit notes, excluding taxes. This is not cash collected.', 'Review revenue',
            amount='amount_untaxed_signed', date='invoice_date', defaults={'create': False})
        add('procurement', 'Purchasing', 'Purchase approvals', 'purchase.order', [('state', '=', 'to approve')],
            'The purchasing approval rule is holding these orders.', 'Check cost and approve', level='approval', order='date_order asc')
        add('buyer', 'Purchasing', 'Pending RFQs', 'purchase.order', [('state', 'in', ['draft', 'sent'])],
            'Awaiting vendor selection or confirmation.', 'Compare vendors', order='date_order asc')
        add('buyer', 'Purchasing', 'Orders placed', 'purchase.order', [('state', '=', 'purchase')],
            'Confirmed orders by approval date.', 'Review purchasing', date='date_approve')
        add('site stock buyer', 'Purchasing', 'Site shortages', 'mep.material.request', [('state', '=', 'shortage')],
            'Current supply falls short of a site request.', 'Check supply and quotes', level='risk')
        add('certify', 'Projects', 'Progress claims', 'mep.ra.bill', [('state', '=', 'submitted')],
            'Submitted work needs certification against the BOQ.', 'Verify quantities', level='approval')
        add('billing', 'Finance', 'Certified claims', 'mep.ra.bill', [('state', '=', 'certified')],
            'Certified work is ready for invoicing.', 'Prepare invoice')
        add('stock', 'Inventory', 'Late transfers', 'stock.picking',
            [('state', 'not in', ['done', 'cancel']), ('scheduled_date', '<', now)],
            'The scheduled transfer time has passed.', 'Check reservations', level='risk', order='scheduled_date asc')
        add('stock', 'Inventory', 'Replenishment', 'stock.warehouse.orderpoint', [('qty_to_order', '>', 0)],
            'Reordering rules suggest a positive quantity.', 'Review quantities')
        for code, label in [('incoming', 'Receipts'), ('outgoing', 'Deliveries'), ('internal', 'Internal transfers')]:
            add('stock', 'Inventory', label, 'stock.picking',
                [('picking_type_id.code', '=', code), ('state', 'not in', ['done', 'cancel'])],
                'Pending stock movement. Verify quantities and tracking before validation.', 'Review transfer', order='scheduled_date asc')
        add('stock', 'Inventory', 'Stock movements', 'stock.move',
            [('state', '=', 'done')], 'Completed stock movements by transfer date.', 'Review movements', date='date')
        add('factory', 'Manufacturing', 'Production orders', 'mrp.production',
            [('state', 'not in', ['done', 'cancel'])], 'Work is not yet complete.', 'Check components')
        add('leave', 'People', 'Time off requests', 'hr.leave', [('state', 'in', ['confirm', 'validate1'])],
            'Review coverage and the required approval level.', 'Check coverage', level='approval')
        add('hiring', 'People', 'Applications received', 'hr.applicant', [],
            'Applications created in this period.', 'Review candidates', date='create_date')
        add('people', 'People', 'Employee directory', 'hr.employee', [],
            'Review reporting lines, departments and work contacts.', 'Review departments')
        add('', 'My work', 'My time off', 'hr.leave',
            [('employee_id.user_id', '=', env.uid), ('state', 'in', ['confirm', 'validate1'])],
            'Your requests awaiting a decision.', 'Check requests')
        add('admin', 'Administration', 'Internal users', 'res.users', [('share', '=', False)],
            'Review access when responsibilities change.', 'Review permissions')
        activities = []
        for work in env['mail.activity'].search([('user_id', '=', env.uid)], order='date_deadline, id', limit=40):
            if work.res_model not in env:
                continue
            rec = env[work.res_model].browse(work.res_id)
            if not rec.exists() or not rec.has_access('read'):
                continue
            if 'company_id' in rec._fields and rec.company_id and rec.company_id != company:
                continue
            activities.append(dict(id=work.id, name=rec.display_name, model=work.res_model, resId=work.res_id,
                                   summary=work.summary or work.activity_type_id.display_name,
                                   due=work.date_deadline, late=work.date_deadline < today, version=str(work.write_date)))
            if len(activities) == 12:
                break
        targets = list(self._targets(roles))
        allowed = {target['model'] for target in targets}
        recent = []
        for row in (opt.get('recent') or [])[:5]:
            if not isinstance(row, dict) or not isinstance(row.get('id'), int):
                continue
            model = row.get('model')
            if not isinstance(model, str) or model not in allowed:
                continue
            obj = env[model].with_company(company)
            domain = [('id', '=', row['id'])]
            if 'company_id' in obj._fields:
                domain.append(('company_id', 'in', [False, company.id]))
            try:
                record = obj.search(domain, limit=1)
                if record:
                    recent.append(dict(model=model, id=record.id, name=record.display_name))
            except AccessError:
                continue
        return dict(name=env.user.name, uid=env.uid, roles=sorted(roles), company=company.id,
                    currency=company.currency_id.name, companies=env.companies.read(['name']),
                    teams=teams, team=team, owner=owner, users=users, cards=cards, activities=activities,
                    targets=targets, recent=recent, restricted=sorted(set(unavailable)))
