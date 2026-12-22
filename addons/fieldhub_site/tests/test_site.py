from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestSite(TransactionCase):
    def setUp(self):
        super().setUp()
        workspace = self.env['fieldhub.workspace'].create(dict(name='W', company_id=self.env.company.id, enabled=True))
        native = self.env['project.project'].create(dict(name='P', company_id=self.env.company.id, privacy_visibility='followers'))
        project = self.env['fieldhub.secure.project'].create(dict(name='P', workspace_id=workspace.id, native_id=native.id))
        package = self.env['fieldhub.work.package'].create(dict(name='HVAC', project_id=project.id))
        self.model = self.env['fieldhub.site.record']
        self.values = dict(name='Duct clash', package_id=package.id)

    def test_workflow(self):
        first, second = self.model.create([dict(self.values), dict(self.values)])
        self.assertEqual([first.reference, second.reference], ['RFI-001', 'RFI-002'])
        self.assertEqual(self.model.create(dict(self.values)).reference, 'RFI-003')
        with self.assertRaises(AccessError):
            first.write(dict(state='closed'))
        first.action_issue()
        with self.assertRaises(AccessError):
            first.write(dict(name='Changed'))
        with self.assertRaises(ValidationError):
            first.action_close()
        with self.assertRaises(ValidationError):
            first.action_answer()
        first.response = 'Reroute above beam'
        first.action_answer()
        first.action_close()
        self.assertEqual(first.state, 'closed')

    def test_diary(self):
        vals = dict(self.values, kind='diary', diary_date='2026-12-22')
        diary = self.model.create(dict(vals))
        diary.action_issue()
        diary.action_close()
        self.assertEqual(diary.reference, 'SD-001')

    def test_outsider_admin_sees_nothing(self):
        self.model.create(dict(self.values))
        admin = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Other admin', 'login': 'other@example.com',
            'group_ids': [(6, 0, [self.env.ref('fieldhub_access.group_company_admin').id])]})
        self.assertFalse(self.model.with_user(admin).search([]))
