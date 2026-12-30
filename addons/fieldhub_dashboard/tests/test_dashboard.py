from odoo import Command
from odoo.tests import HttpCase, tagged


@tagged('post_install', '-at_install')
class TestDashboard(HttpCase):
    def user(self, login, *groups):
        return self.env['res.users'].with_context(no_reset_password=True).create({
            'name': login, 'login': login, 'password': login + '-pass-123',
            'group_ids': [Command.set([self.env.ref(g).id for g in ('base.group_user',) + groups])]})

    def test_figures_follow_access_and_screen_opens(self):
        boss = self.user('dash-boss', 'fieldhub_access.group_master', 'project.group_project_manager',
                         'fieldhub_mep_field_finance.group_mep_finance')
        plain = self.user('dash-plain')
        data = self.env['fieldhub.dashboard'].with_user(boss).get_data()
        self.assertIn('claims', [c['key'] for c in data['cards']])
        limited = self.env['fieldhub.dashboard'].with_user(plain).get_data()
        self.assertNotIn('claims', [c['key'] for c in limited['cards']])
        self.assertFalse(limited['actions'])
        self.browser_js('/odoo/action-fieldhub_dashboard.action_dashboard', '''(async () => {
            document.querySelector('.fh-card[data-key=rfi]').click();
            for (let i = 0; i < 80; i++) {
                if (document.querySelector('.o_list_view')) { console.log('test successful'); return; }
                await new Promise(r => setTimeout(r, 100));
            }
            console.error('list did not open');
        })();''', login='dash-boss', ready="document.querySelector('.fh-card') !== null")

    def test_project_filter_and_money(self):
        project = self.env['project.project'].create({'name': 'Money', 'company_id': self.env.company.id})
        self.env['mep.boq.line'].create({'project_id': project.id, 'code': 'A', 'description': 'A',
                                         'contract_qty': 10, 'unit_rate': 100})
        boss = self.user('dash-money', 'fieldhub_access.group_master', 'project.group_project_manager',
                         'fieldhub_mep_field_finance.group_mep_finance')
        data = self.env['fieldhub.dashboard'].with_user(boss).get_data(project.id)
        self.assertEqual((data['selected'], len(data['position'])), (project.id, 1))
        self.assertIn('1,000', data['position'][0]['contract'])
        self.assertIn('1,000', data['totals']['contract'])
        clerk = self.user('dash-clerk', 'fieldhub_mep_field_finance.group_mep_field_user')
        project.mep_user_ids = [Command.link(clerk.id)]
        limited = self.env['fieldhub.dashboard'].with_user(clerk).get_data()
        self.assertFalse(any(row['cost'] or row['margin'] for row in limited['position']),
                         'Cost and margin are for finance only')

    def test_project_flow_leads_to_the_next_step(self):
        boss = self.user('flow-boss', 'fieldhub_access.group_master', 'project.group_project_manager',
                         'fieldhub_mep_field_finance.group_mep_finance')
        workspace = self.env['fieldhub.workspace'].create(
            {'name': 'Flow', 'company_id': self.env.company.id, 'enabled': True})
        outside = self.env['mep.project.setup'].with_user(boss).create(
            {'name': 'Private', 'workspace_id': workspace.id, 'partner_id': self.env['res.partner'].create(
                {'name': 'X'}).id})
        self.assertEqual(outside.action_create()['tag'], 'display_notification')
        workspace.admin_ids = [Command.link(boss.id)]
        client = self.env['res.partner'].create({'name': 'Flow client'})
        wizard = self.env['mep.project.setup'].with_user(boss).create(
            {'name': 'Flow', 'workspace_id': workspace.id, 'partner_id': client.id})
        project = self.env['project.project'].with_user(boss).browse(wizard.action_create()['res_id'])
        self.assertIn('BOQ', project.fh_next)
        self.assertEqual(project.action_fh_boq()['res_model'], 'mep.boq.import')
        log = project.action_fh_logs()
        self.assertEqual((log['view_mode'], log['context']['default_project_id']), ('form', project.id))
        self.assertTrue(project.action_fh_documents()['context']['default_package_id'])
        self.assertEqual(project.action_fh_claims()['context']['default_partner_id'], client.id)
        self.browser_js('/odoo/action-project.open_view_project_all/%s' % project.id, '''
            if (document.querySelectorAll('.fh-step').length === 6) console.log('test successful');
            else console.error('steps missing');''', login='flow-boss', ready="document.querySelector('.fh-step') !== null")
