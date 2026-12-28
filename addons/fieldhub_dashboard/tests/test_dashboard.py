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
