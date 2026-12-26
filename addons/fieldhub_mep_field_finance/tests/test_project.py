from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged
from odoo.tools.binary import BinaryBytes


@tagged('post_install', '-at_install')
class TestProjectTools(TransactionCase):
    def setUp(self):
        super().setUp()
        env = self.env
        self.admin = env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Office', 'login': 'office', 'group_ids': [Command.set([
                env.ref('fieldhub_access.group_company_admin').id,
                env.ref('fieldhub_mep_field_finance.group_mep_field_approver').id])]})
        self.workspace = env['fieldhub.workspace'].create({'name': 'W', 'company_id': env.company.id,
                                                           'enabled': True, 'admin_ids': [Command.link(self.admin.id)]})
        self.client = env['res.partner'].create({'name': 'Client'})
        wizard = env['mep.project.setup'].with_user(self.admin).create({
            'name': 'Clinic', 'workspace_id': self.workspace.id, 'partner_id': self.client.id,
            'site_address': 'Triq 1', 'packages': 'HVAC, Electrical'})
        self.project = env['project.project'].browse(wizard.action_create()['res_id'])
        self.secure = env['fieldhub.secure.project'].search([('native_id', '=', self.project.id)])

    def upload(self, text):
        wizard = self.env['mep.boq.import'].with_user(self.admin).create(
            {'project_id': self.project.id, 'file': BinaryBytes(text.encode()), 'filename': 'boq.csv'})
        return wizard.action_import()

    def test_setup_boq_documents_variation(self):
        packages = self.env['fieldhub.work.package'].search([('project_id', '=', self.secure.id)])
        self.assertEqual((len(packages), self.project.mep_site_address), (2, 'Triq 1'))
        head = 'code,description,unit,qty,rate\n'
        with self.assertRaises(UserError):
            self.upload(head + 'A,Duct,m,10,5\nB,Bad,m,ten,5\n')
        self.assertFalse(self.project.mep_boq_ids)
        self.upload(head + 'A,Duct,m,"1,000",5\n')
        self.upload(head + 'A,Duct,m,"1,000",6\n')
        self.project.invalidate_recordset()
        self.assertEqual((len(self.project.mep_boq_ids), self.project.mep_contract_value), (1, 6000))

        document = self.env['fieldhub.drawing'].with_user(self.admin).create({
            'package_id': packages[0].id, 'category': 'method', 'number': 'MS-1', 'title': 'Lifting',
            'revision': 'A', 'attachment': BinaryBytes(b'method'), 'attachment_name': 'ms.txt'})
        self.assertEqual(document.status, 'current')

        variation = self.env['fieldhub.site.record'].with_user(self.admin).create(
            {'name': 'Extra damper', 'package_id': packages[0].id, 'kind': 'variation'})
        with self.assertRaises(UserError):
            variation.action_add_to_contract()
        variation.action_issue()
        variation.write({'outcome': 'approved'})
        variation.action_answer()
        variation.write({'client_value': 750})
        variation.action_add_to_contract()
        self.assertEqual(variation.sudo().mep_boq_line_id.contract_amount, 750)
        with self.assertRaises(UserError):
            variation.action_add_to_contract()

    def test_other_admin_cannot_create(self):
        outsider = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Out', 'login': 'out', 'group_ids': [Command.set(
                [self.env.ref('fieldhub_access.group_company_admin').id])]})
        wizard = self.env['mep.project.setup'].with_user(outsider).create(
            {'name': 'X', 'workspace_id': self.workspace.id, 'partner_id': self.client.id})
        with self.assertRaises(AccessError):
            wizard.action_create()

    def test_one_application_and_one_setup(self):
        app = self.env.ref('project.menu_main_pm')
        for xmlid in ('fieldhub_access.root', 'fieldhub_site.menu_site', 'fieldhub_mep_field_finance.root',
                      'fieldhub_mep_field_finance.menu_setup'):
            self.assertEqual(self.env.ref(xmlid).parent_id, app, xmlid)
        self.assertFalse(self.env.ref('fieldhub_mep_field_finance.menu_fieldhub_new_project', False))
        worker = self.env['res.users'].with_context(no_reset_password=True).create(
            {'name': 'Worker', 'login': 'one-setup', 'group_ids': [Command.set([self.env.ref('base.group_user').id])]})
        values = {'name': 'Once', 'workspace_id': self.workspace.id, 'partner_id': self.client.id,
                  'user_ids': [Command.set(worker.ids)]}
        limited = self.env['mep.project.setup'].with_user(self.admin).create(dict(values, name='Invite only'))
        limited.action_create()
        self.assertFalse(self.env['fieldhub.membership'].search([('user_id', '=', worker.id)]),
                         'A company administrator cannot grant access directly')
        master = self.env['res.users'].with_context(no_reset_password=True).create(
            {'name': 'Platform', 'login': 'platform', 'group_ids': [Command.set(
                [self.env.ref('fieldhub_access.group_master').id])]})
        wizard = self.env['mep.project.setup'].with_user(master).create(values)
        project = self.env['project.project'].browse(wizard.action_create()['res_id'])
        grant = self.env['fieldhub.membership'].search([('user_id', '=', worker.id)])
        self.assertEqual((len(grant.package_ids), project.mep_user_ids), (3, worker))
        self.assertIn(app.id, self.env['ir.ui.menu'].with_user(worker)._visible_menu_ids())
        self.assertTrue(self.env['fieldhub.site.record'].with_user(worker).create(
            {'name': 'RFI', 'package_id': grant.package_ids[0].id}))
        grant.with_user(master).active = False
        self.assertFalse(project.mep_user_ids)

    def test_daily_log_replaces_diary(self):
        log = self.env['mep.site.capture'].create({'project_id': self.project.id, 'weather': 'Rain',
                                                   'delays': 'Crane stopped'})
        log.action_submit()
        self.assertEqual((log.state, log.workers), ('posted', 0))
        with self.assertRaises(UserError):
            self.env['mep.site.capture'].create({'project_id': self.project.id}).action_submit()
        self.assertFalse(self.env.ref('fieldhub_site.menu_diary').active)
        sheets = {name: rows for name, header, rows in self.secure._handover_sheets()}
        self.assertEqual(sheets['daily-log.csv'][0][5], 'Crane stopped')
