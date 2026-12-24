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

    def test_project_and_documents_are_on_the_fieldhub_menu(self):
        menus = self.env['ir.ui.menu'].with_user(self.admin)._visible_menu_ids()
        for name in ('menu_fieldhub_new_project', 'menu_fieldhub_documents'):
            menu = self.env.ref('fieldhub_mep_field_finance.%s' % name)
            self.assertIn(menu.id, menus)
            self.assertEqual(menu.parent_id, self.env.ref('fieldhub_access.root'))
        view = self.env['fieldhub.secure.project'].get_views([(False, 'list')])['views']['list']['arch']
        self.assertIn('create="0"', view)
