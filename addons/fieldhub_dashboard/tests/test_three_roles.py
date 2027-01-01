import json

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import HttpCase, tagged
from odoo.tools.binary import BinaryBytes
from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.addons.fieldhub_mep_field_finance.tests.test_material import png


@tagged('post_install', '-at_install')
class TestThreeRoles(AccountTestInvoicingCommon, HttpCase):
    """One job run by separate people, from project setup to a paid invoice and handover."""

    def person(self, login, *groups):
        return self.env['res.users'].with_context(no_reset_password=True).create({
            'name': login, 'login': login, 'password': login + '-pass-123', 'email': login + '@example.com',
            'company_id': self.env.company.id, 'company_ids': [Command.set(self.env.company.ids)],
            'group_ids': [Command.set([self.env.ref(g).id for g in groups])]})

    def post(self, url, **params):
        reply = self.url_open(url, data=json.dumps({'jsonrpc': '2.0', 'params': params}),
                              headers={'Content-Type': 'application/json'}).json()
        self.assertNotIn('error', reply, reply.get('error'))
        return reply['result']

    def test_whole_job_by_role(self):
        env, today = self.env(su=True), fields.Date.today()
        office = self.person('e2e-office', 'fieldhub_access.group_master', 'project.group_project_manager',
                             'fieldhub_mep_field_finance.group_mep_finance')
        worker = self.person('e2e-worker', 'base.group_user', 'fieldhub_mep_field_finance.group_mep_field_user')
        keeper = self.person('e2e-keeper', 'base.group_user', 'stock.group_stock_user')
        client = self.person('e2e-client', 'base.group_portal')
        env.company.mep_day_rate = 100
        env.company.mep_retention_account_id = env['account.account'].create(
            {'name': 'Retention', 'code': 'E2ERET', 'account_type': 'asset_current'})
        workspace = env['fieldhub.workspace'].create({'name': 'E2E', 'company_id': env.company.id, 'enabled': True,
                                                      'admin_ids': [Command.link(office.id)]})

        # 1. Office sets up the project, uploads the BOQ and a drawing.
        wizard = env['mep.project.setup'].with_user(office).create({
            'name': 'E2E Plant room', 'workspace_id': workspace.id, 'partner_id': client.partner_id.id,
            'user_ids': [Command.set(worker.ids)]})
        project = env['project.project'].with_user(office).browse(wizard.action_create()['res_id'])
        env['mep.boq.import'].with_user(office).create({
            'project_id': project.id, 'filename': 'boq.csv',
            'file': BinaryBytes(b'code,description,unit,qty,rate\nA1,Valves,,10,500\n')}).action_import()
        boq = env['mep.boq.line'].search([('project_id', '=', project.id)])
        package = env['fieldhub.work.package'].search([('project_id.native_id', '=', project.id)], limit=1)
        env['fieldhub.drawing'].with_user(office).create({
            'package_id': package.id, 'number': 'M-1', 'title': 'Layout', 'revision': 'A',
            'attachment': BinaryBytes(b'drawing'), 'attachment_name': 'm1.txt'})

        # The assigned worker can read the project, but no prices and no changes.
        mine = env['project.project'].with_user(worker).browse(project.id)
        self.assertEqual(mine.read(['name'])[0]['name'], 'E2E Plant room')
        for field in ('mep_contract_value', 'mep_retention_percent'):
            with self.assertRaises(AccessError):
                mine.read([field])
        with self.assertRaises(AccessError):
            env['mep.boq.line'].with_user(worker).browse(boq.id).read(['unit_rate'])
        with self.assertRaises(AccessError):
            mine.write({'name': 'Changed'})
        with self.assertRaises(AccessError):
            env['project.project'].with_user(client).browse(project.id).read(['name'])
        self.browser_js('/odoo/action-project.open_view_project_all/%s' % project.id, '''
            if (document.querySelectorAll('.fh-step').length === 5) console.log('test successful');
            else console.error('flow steps: ' + document.querySelectorAll('.fh-step').length);''',
            login='e2e-worker', ready="document.querySelector('.fh-step') !== null")

        # The company administrator adds a new site worker without any help.
        boss = self.person('e2e-boss', 'fieldhub_access.group_company_admin')
        workspace.admin_ids = [Command.link(boss.id)]
        secure_project = env['fieldhub.secure.project'].search([('native_id', '=', project.id)])
        form = env['mep.staff.add'].with_user(boss).create({'name': 'New Fitter', 'email': 'New.Fitter@example.com',
            'workspace_id': workspace.id, 'project_ids': [Command.set(secure_project.ids)]})
        form.action_create()
        hired = env['res.users'].search([('login', '=', 'new.fitter@example.com')])
        self.assertIn('token=', form.setup_link)
        self.assertEqual((hired.share, hired.company_ids, hired in project.sudo().mep_user_ids),
                         (False, env.company, True))
        self.assertFalse(hired.has_group('base.group_system') or hired.has_group('fieldhub_access.group_company_admin'))
        self.assertTrue(env['project.project'].with_user(hired).browse(project.id).read(['name']))
        with self.assertRaises(UserError):
            env['mep.staff.add'].with_user(boss).create({'name': 'Dup', 'email': 'e2e-office@example.com',
                                                         'workspace_id': workspace.id}).action_create()
        with self.assertRaises(AccessError):
            env['mep.staff.add'].with_user(worker).create({'name': 'No', 'email': 'no@example.com',
                                                           'workspace_id': workspace.id})

        # 2. Worker asks for material from the phone app; storekeeper delivers; worker signs.
        product = env['product.product'].create({'name': 'E2E valve', 'type': 'consu', 'is_storable': True,
                                                 'standard_price': 20})
        env['stock.quant']._update_available_quantity(product, env.company._mep_supply(), 10)
        self.authenticate('e2e-worker', 'e2e-worker-pass-123')
        sent = self.post('/mep/sync', records=[{'kind': 'material_request', 'client_uuid': 'e2e-mr',
                                                'project_id': project.id, 'lines': [{'product_id': product.id, 'qty': 4}]}])
        self.assertEqual(sent[0]['status'], 'submitted', sent)
        request = env['mep.material.request'].search([('client_uuid', '=', 'e2e-mr')])
        request.with_user(keeper).action_check_stock()
        request.with_user(keeper).action_deliver()
        delivery = request.sudo().picking_ids
        signed = self.post('/mep/delivery/sign', record={'client_uuid': 'e2e-sign', 'picking_id': delivery.id,
                                                         'signature': png(), 'lines': []})
        self.assertEqual(signed['status'], 'signed', signed)

        # 3. Worker sends the daily log and raises an RFI; office answers and closes it.
        logged = self.post('/mep/sync', records=[{
            'client_uuid': 'e2e-log', 'project_id': project.id, 'weather': 'Dry', 'note': 'Valves fitted',
            'labour_lines': [{'headcount': 2, 'hours': 8}],
            'material_lines': [{'product_id': product.id, 'qty': 4}],
            'progress_lines': [{'boq_line_id': boq.id, 'qty_done': 4}]}])
        self.assertEqual(logged[0]['status'], 'posted', logged)
        rfi = env['fieldhub.site.record'].with_user(worker).create({'name': 'Valve access', 'package_id': package.id})
        rfi.action_issue()
        rfi.write({'response': 'Use the side panel'})
        rfi.action_answer()
        rfi.with_user(office).action_close()

        # 4. Office claims, invoices and posts.
        bill = env['mep.ra.bill'].with_user(office).create({'project_id': project.id, 'partner_id': client.partner_id.id})
        bill.action_pull()
        bill.action_submit()
        bill.action_certify()
        bill.action_invoice()
        invoice = bill.sudo().invoice_id
        invoice.action_post()
        self.assertEqual(invoice.amount_total, 1900)

        # 5. Client sees the project online and pays with the test provider.
        project.sudo().mep_client_portal = True
        log = env['mep.site.capture'].search([('client_uuid', '=', 'e2e-log')])
        log.with_user(office).write({'client_note': 'Valves are in'})
        log.with_user(office).action_share_client()
        self.authenticate('e2e-client', 'e2e-client-pass-123')
        page = self.url_open('/my/construction/%s' % project.id).text
        self.assertIn('Valves are in', page)
        self.assertIn(invoice.name, page)
        provider = env.ref('payment.payment_provider_demo')
        provider.write({'is_published': True, 'company_id': env.company.id})
        provider.journal_id = self.company_data['default_journal_bank']
        method = provider.payment_method_ids[:1]
        method.active = True
        transaction = env['payment.transaction'].sudo().create({
            'provider_id': provider.id, 'payment_method_id': method.id, 'partner_id': client.partner_id.id,
            'operation': 'online_redirect', 'amount': 1900, 'currency_id': invoice.currency_id.id, 'reference': 'E2E-PAY',
            'invoice_ids': [Command.set(invoice.ids)]})
        transaction.with_context(payment_safe_write=True)._process({'reference': 'E2E-PAY', 'simulated_state': 'done',
                                      'payment_details': '1111'})
        transaction.with_context(payment_safe_write=True)._post_process()
        self.assertEqual(transaction.state, 'done', transaction.state_message)
        invoice.invalidate_recordset()
        self.assertIn(invoice.payment_state, ('paid', 'in_payment'))

        # 6. Figures and handover agree.
        data = env['fieldhub.dashboard'].with_user(office).get_data(project.id)
        self.assertIn('5,000', data['totals']['contract'])
        self.assertIn('2,000', data['totals']['installed'])
        secure = env['fieldhub.secure.project'].search([('native_id', '=', project.id)])
        self.authenticate('e2e-office', 'e2e-office-pass-123')
        self.assertEqual(self.url_open('/fieldhub/handover/%s' % secure.id).status_code, 200)
