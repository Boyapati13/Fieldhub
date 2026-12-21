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
        page = self.url_open('/fieldhub')
        self.assertEqual(page.status_code, 200)
        self.assertIn('My projects', page.text)
