from datetime import timedelta
from odoo import Command, fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, tagged, HttpCase


@tagged('post_install', '-at_install')
class TestAccess(TransactionCase):
    def setUp(self):
        super().setUp()
        self.user = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Reviewer', 'login': 'testreviewer@example.com', 'email': 'testreviewer@example.com',
            'group_ids': [Command.set([self.env.ref('base.group_portal').id])]})
        self.w = self.env['fieldhub.workspace'].sudo().create(dict(name='North', company_id=self.env.company.id, enabled=True))
        self.p, self.q = [self.env['fieldhub.secure.project'].sudo().create(dict(
            name=name, workspace_id=self.w.id, native_id=self.env['project.project'].sudo().create(
                dict(name=name, company_id=self.env.company.id, privacy_visibility='followers')).id)) for name in ['One','Two']]
        self.a, self.b = self.env['fieldhub.work.package'].sudo().create([
            dict(name='A', project_id=self.p.id), dict(name='B', project_id=self.q.id)])
        self.grants = self.env['fieldhub.membership'].with_user(self.user)
        self.values = dict(project_id=self.p.id, role='engineer', package_ids=[Command.set([self.a.id])])

    def test_private_tasks_stay_usable(self):
        # A task with no project is a personal to-do; FieldHub rules must not touch it.
        user = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Todo', 'login': 'todo-user',
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id])]})
        task = self.env['project.task'].with_user(user).create({'name': 'Mine', 'user_ids': [(6, 0, user.ids)]})
        task.write({'name': 'Still mine'})
        self.assertEqual(task.name, 'Still mine')
        task.unlink()

    def test_isolation(self):
        grant = self.grants.sudo().create(dict(self.values, user_id=self.user.id))
        self.assertEqual(self.grants._current().ids, [grant.id])
        self.assertFalse(grant._authorize(self.b, 'submit'))
        with self.assertRaises(AccessError):
            self.grants.create(dict(self.values, user_id=self.user.id))
        with self.assertRaises(AccessError):
            self.env['fieldhub.submission'].with_user(self.user)._perform(self.b.id, 'submit', 'x')
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            grant.write(dict(package_ids=[Command.set([self.b.id])]))
        grant.access_until = fields.Datetime.now() - timedelta(hours=1)
        self.assertFalse(self.grants._current())
        grant.access_until = False
        self.w.enabled = False
        self.assertFalse(self.grants._current())

    def test_company_boundary(self):
        admin = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Company admin', 'login': 'companyadmin@example.com',
            'group_ids': [Command.set([self.env.ref('fieldhub_access.group_company_admin').id])]})
        projects = self.env['fieldhub.secure.project'].with_user(admin)
        self.assertFalse(projects.search([]))
        admin.sudo().group_ids = [Command.link(self.env.ref('project.group_project_manager').id)]
        native = self.env['project.project'].with_user(admin)
        criteria = [('id', '=', self.p.native_id.id)]
        self.assertFalse(native.search(criteria))
        self.w.admin_ids = [Command.link(admin.id)]
        self.assertTrue(native.search(criteria))
        self.assertEqual(set(projects.search([]).ids), {self.p.id, self.q.id})
        with self.assertRaises(AccessError):
            self.w.with_user(admin).write({'enabled': False})
        self.assertFalse(self.env['project.project'].with_user(self.user).search([('id', '=', self.p.native_id.id)]))
        self.w.admin_ids = [Command.clear()]
        self.assertFalse(native.search(criteria))
        self.assertFalse(projects.search([]))

    def test_review(self):
        grant = self.grants.sudo().create(dict(self.values, user_id=self.user.id, delegated=True, authority_level=2))
        work = self.env['fieldhub.submission'].with_user(self.user)
        entry = work._perform(self.a.id, 'submit', 'Ready')
        entry.flush_recordset()
        with self.assertRaises(AccessError):
            work._perform(self.a.id, 'approve', item=entry.id)
        reviewer = self.env.ref('base.user_admin')
        approval = self.grants.sudo().create(dict(self.values, user_id=reviewer.id,
            role='manager', delegated=True, authority_level=4))
        with self.assertRaises(AccessError):
            work.with_user(reviewer)._perform(self.a.id, 'approve', item=entry.id)
        approval.authority_level = 3
        work.with_user(reviewer)._perform(self.a.id, 'approve', item=entry.id)
        self.assertEqual(entry.approved_by, reviewer)
        grant.active = False
        with self.assertRaises(AccessError):
            work._perform(self.a.id, 'submit', 'Revoked')

    def test_new_account(self):
        from unittest.mock import patch
        address = 'new-architect@example.com'
        invitation = self.env['fieldhub.invitation'].sudo().create(dict(self.values, email=address, role='architect'))
        with patch.object(type(self.env['res.users']), '_action_reset_password') as activation:
            invitation.action_send()
        activation.assert_called_once_with(signup_type='signup')
        user = invitation.recipient_id
        self.assertTrue(user.share)
        self.assertFalse(user.sudo().has_group('base.group_user'))
        self.assertFalse(self.grants.with_user(user)._current())
        message = self.env['mail.mail'].sudo().search([
            ('email_to', '=', address), ('subject', '=', 'FieldHub project invitation')], limit=1)
        from lxml import html
        code = html.fromstring(message.body_html).xpath('//code/text()')[0]
        invitation.flush_recordset()
        invitation.with_user(user)._redeem(code)
        self.assertEqual(self.grants.with_user(user)._current().package_ids, self.a)
        self.assertFalse(self.grants.with_user(user)._current()._authorize(self.b, 'view'))

    def test_send_cancel(self):
        invitation = self.env['fieldhub.invitation'].sudo().create(dict(self.values, email=self.user.email))
        invitation.action_send()
        self.assertEqual(invitation.recipient_id, self.user)
        self.assertTrue(invitation.token_digest)
        invitation.action_cancel()
        self.assertFalse(invitation.token_digest)
        self.assertTrue(invitation.consumed)

    def test_invite(self):
        import hashlib
        code = 'x' * 43
        inv = self.env['fieldhub.invitation'].sudo().create(dict(self.values, email=self.user.email))
        inv.write(dict(
            recipient_id=self.user.id, expires_at=fields.Datetime.now()+timedelta(hours=1),
            token_digest=hashlib.sha256(code.encode()).hexdigest()))
        inv.flush_recordset()
        with self.assertRaises(AccessError):
            inv.with_user(self.env.ref('base.user_admin'))._redeem(code)
        inv.with_user(self.user)._redeem(code)
        self.assertTrue(self.grants._current())
        with self.assertRaises(AccessError):
            inv.with_user(self.user)._redeem(code)


@tagged('post_install', '-at_install')
class TestPages(HttpCase):
    def test_pages(self):
        login = self.url_open('/web/login')
        self.assertEqual(login.status_code, 200)
        self.assertIn('fieldhub-logo.webp', login.text)
        self.assertNotIn('Powered by <span>Odoo', login.text)
        self.assertEqual(self.url_open('/web/manifest.webmanifest').json()['name'], 'FieldHub')
        self.authenticate('admin', 'admin')
        self.assertEqual(self.url_open('/hub').status_code, 200)
        page = self.url_open('/fieldhub')
        self.assertEqual(page.status_code, 200)
        self.assertIn('My projects', page.text)

    def test_browser_identity(self):
        self.browser_js('/web/login', """
            const logo = document.querySelector('.fieldhub-login-brand img');
            const paper = getComputedStyle(document.querySelector('#wrapwrap')).backgroundImage;
            if (!logo?.naturalWidth || !paper.includes('linear-gradient') ||
                !document.title.includes('FieldHub') || /\\bodoo\\b/i.test(document.body.innerText)) {
                throw new Error('Unexpected login identity or missing assets: ' + document.title);
            }
            console.log('test successful');
        """, ready="document.querySelector('.fieldhub-login-brand img')?.complete")

    def test_browser_dashboard(self):
        self.browser_js('/fieldhub', """
            if (!document.body.innerText.includes('My projects') ||
                !document.querySelector('input[name=csrf_token]') ||
                !document.querySelector('input[name=token]')) {
                throw new Error('Dashboard or invitation form missing');
            }
            console.log('test successful');
        """, login='admin', ready="document.querySelector('input[name=token]') !== null")

    def test_browser_backend(self):
        self.browser_js('/hub', """
            (async () => {
            if (document.querySelector('.fh-desk')) {
                for (let i=0; i<100 && !document.querySelector('.fh-desk-search'); i++) {
                    await new Promise(resolve => setTimeout(resolve,100));
                }
                if (!document.querySelector('.fh-desk-search')) throw Error('Workspace unavailable');
            }
            const navbar = document.querySelector('.o_main_navbar');
            if (!document.body.classList.contains('fieldhub-backend') ||
                getComputedStyle(navbar).backgroundColor !== 'rgb(21, 41, 77)') {
                throw new Error('Backend theme not applied');
            }
            if (window.innerWidth >= 1200) {
                const input = document.querySelector('.fh-filter input');
                if (!input || !document.querySelector('.fh-apps button')) throw Error('App rail missing');
                input.value = 'no-such-app-32347';
                input.dispatchEvent(new Event('input', { bubbles: true }));
                await new Promise(resolve => setTimeout(resolve, 200));
                if (document.querySelector('.fh-apps button')) throw Error('App filter failed');
            }
            console.log('test successful');
            })().catch(e => console.error(e));
        """, login='admin', ready="document.querySelector('.o_main_navbar') !== null")
