import io
import zipfile

import psycopg2

from odoo.exceptions import AccessError
from odoo.tests import HttpCase, TransactionCase, tagged
from odoo.tools import mute_logger


def setup_site(case):
    env = case.env
    case.user = env['res.users'].with_context(no_reset_password=True).create({
        'name': 'Fitter', 'login': 'fitter', 'password': 'fitter-pass-123', 'email': 'fitter@example.com',
        'group_ids': [(6, 0, [env.ref('fieldhub_access.group_field_user').id])]})
    workspace = env['fieldhub.workspace'].create(dict(name='W', company_id=env.company.id, enabled=True))
    packages = []
    for name in ('Mine', 'Other'):
        native = env['project.project'].create(dict(name=name, company_id=env.company.id,
                                                    privacy_visibility='followers'))
        project = env['fieldhub.secure.project'].create(dict(name=name, workspace_id=workspace.id,
                                                             native_id=native.id))
        packages.append(env['fieldhub.work.package'].create(dict(name=name, project_id=project.id)))
    case.mine, case.other = packages
    env['fieldhub.membership'].create(dict(project_id=case.mine.project_id.id, user_id=case.user.id,
                                           role='employee', package_ids=[(6, 0, case.mine.ids)]))


@tagged('post_install', '-at_install')
class TestSiteAccess(TransactionCase):
    def setUp(self):
        super().setUp()
        setup_site(self)
        self.records = self.env['fieldhub.site.record'].with_user(self.user)

    def test_field_workflow_and_isolation(self):
        menus = self.env['ir.ui.menu'].with_user(self.user)._visible_menu_ids()
        self.assertIn(self.env.ref('fieldhub_site.menu_rfi').id, menus)
        rfi = self.records.create(dict(name='Clash', package_id=self.mine.id))
        rfi.write(dict(location='L2'))
        rfi.action_issue()
        rfi.write(dict(response='Reroute'))
        rfi.action_answer()
        for action in (rfi.action_close, rfi.action_void, rfi.action_reopen):
            with self.assertRaises(AccessError):
                action()
        hidden = self.env['fieldhub.site.record'].create(dict(name='Secret', package_id=self.other.id))
        self.assertEqual(self.records.search([]), rfi)
        with self.assertRaises(AccessError):
            hidden.with_user(self.user).read(['name'])
        with self.assertRaises(AccessError):
            self.records.create(dict(name='No', package_id=self.other.id))

    def test_field_inspection_and_approval_limit(self):
        inspection = self.records.create(dict(name='IR test', package_id=self.mine.id, kind='inspection',
                                              template_id=self.env.ref('fieldhub_site.itp_electrical').id))
        inspection.action_issue()
        inspection.check_ids.write({'result': 'pass', 'reading': 'ok'})
        inspection.action_answer()
        self.assertEqual(inspection.outcome, 'approved')
        variation = self.records.create(dict(name='Extra', package_id=self.mine.id, kind='variation'))
        variation.action_issue()
        with self.assertRaises(AccessError):
            variation.action_answer()

    def test_ended_grant_removes_access(self):
        self.records.create(dict(name='Clash', package_id=self.mine.id))
        self.env['fieldhub.membership'].search([('user_id', '=', self.user.id)]).active = False
        self.assertFalse(self.records.search([]))


@tagged('post_install', '-at_install')
class TestDrawing(TransactionCase):
    def setUp(self):
        super().setUp()
        setup_site(self)
        self.drawings = self.env['fieldhub.drawing']

    def issue(self, revision, package=None):
        return self.drawings.create(dict(package_id=(package or self.mine).id, number='M-101',
                                         title='Plant room', revision=revision))

    def test_supersede_chain_and_unique_current(self):
        a, b, c = self.issue('A'), self.issue('B'), self.issue('C')
        self.assertEqual((a.superseded_by, b.superseded_by, c.status), (b, c, 'current'))
        self.assertEqual([a.status, b.status], ['superseded', 'superseded'])
        with self.assertRaises(psycopg2.IntegrityError), mute_logger('odoo.sql_db'), self.env.cr.savepoint():
            self.env.cr.execute("UPDATE fieldhub_drawing SET status='current' WHERE id=%s", [a.id])

    def test_field_read_only(self):
        mine = self.issue('A')
        self.issue('A', self.other)
        view = self.drawings.with_user(self.user)
        self.assertEqual(view.search([]), mine)
        with self.assertRaises(AccessError):
            view.create(dict(package_id=self.mine.id, number='M-101', title='x', revision='B'))
        self.assertEqual(mine.status, 'current')


@tagged('post_install', '-at_install')
class TestSiteBrowser(HttpCase):
    browser_size = '1024x768'

    def test_tablet_views(self):
        setup_site(self)
        self.env['fieldhub.site.record'].create(dict(name='Tablet RFI', package_id=self.mine.id))
        for action in ('action_rfi', 'action_drawing'):
            self.browser_js('/odoo/action-fieldhub_site.%s' % action, "console.log('test successful')",
                            login='fitter', ready="document.querySelector('.o_list_view') !== null")


@tagged('post_install', '-at_install')
class TestPermitHandover(HttpCase):
    def test_permit_approval_and_pack(self):
        setup_site(self)
        permit = self.env['fieldhub.site.record'].with_user(self.user).create(dict(
            name='Weld riser', package_id=self.mine.id, kind='permit', permit_type='hot_work',
            valid_from='2026-12-23', due_date='2026-12-24'))
        permit.action_issue()
        with self.assertRaises(AccessError):
            permit.action_answer()
        admin = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Boss', 'login': 'boss', 'password': 'boss-pass-123',
            'group_ids': [(6, 0, [self.env.ref('fieldhub_access.group_company_admin').id])]})
        self.mine.project_id.workspace_id.admin_ids = [(4, admin.id)]
        permit.with_user(admin).write({'outcome': 'approved'})
        permit.with_user(admin).action_answer()
        self.assertEqual((permit.reference, permit.state), ('PTW-001', 'answered'))
        self.authenticate('boss', 'boss-pass-123')
        response = self.url_open('/fieldhub/handover/%s' % self.mine.project_id.id)
        archive = zipfile.ZipFile(io.BytesIO(response.content))
        self.assertIn('PTW-001', archive.read('registers.csv').decode())
        self.authenticate('fitter', 'fitter-pass-123')
        self.assertEqual(self.url_open('/fieldhub/handover/%s' % self.mine.project_id.id).status_code, 403)
