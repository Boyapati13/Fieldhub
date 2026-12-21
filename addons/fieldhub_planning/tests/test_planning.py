# SPDX-License-Identifier: LGPL-3.0-or-later
from datetime import timedelta
from odoo import Command, fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, HttpCase, tagged


@tagged('post_install', '-at_install')
class TestPlanning(TransactionCase):
    def setUp(self):
        super().setUp()
        env = self.env
        w = env['fieldhub.workspace'].sudo().create(dict(name='Sites', company_id=env.company.id, enabled=True))
        native = env['project.project'].sudo().create(dict(name='West', company_id=env.company.id, privacy_visibility='followers'))
        self.project = env['fieldhub.secure.project'].sudo().create(dict(name='West', workspace_id=w.id, native_id=native.id))
        self.a, self.b = env['fieldhub.work.package'].sudo().create([dict(name=n, project_id=self.project.id) for n in ('Roof', 'Ground')])
        self.person = env['res.users'].sudo().with_context(no_reset_password=True).create(dict(
            name='Foreman', login='foreman@example.org', email='foreman@example.org',
            group_ids=[Command.set([env.ref('base.group_portal').id])]))
        self.grant = env['fieldhub.membership'].sudo().create(dict(project_id=self.project.id, user_id=self.person.id,
            role='employee', package_ids=[Command.set(self.a.ids)]))
        self.shifts = env['fieldhub.shift'].sudo()
        self.portal = self.shifts.with_user(self.person)
        self.start = fields.Datetime.now() + timedelta(days=14)
        self.vals = dict(name='Inspection', package_id=self.a.id, start_at=self.start, end_at=self.start+timedelta(hours=6))

    def test_scoped_schedule(self):
        own, other, wrong = self.shifts.create([self.vals, dict(self.vals, package_id=self.b.id), dict(self.vals, role='architect')])
        self.assertFalse(self.portal._mine())
        (own | other | wrong).action_publish()
        self.assertEqual([s.id for s, g in self.portal._mine()], own.ids)
        with self.assertRaises(AccessError):
            self.portal.search([])
        with self.assertRaises(AccessError):
            self.portal._respond(other.id, 'claim')
        self.portal._respond(own.id, 'claim')
        self.assertEqual(own.member_id, self.grant)
        with self.assertRaises(AccessError):
            self.portal._respond(own.id, 'claim')
        self.portal._respond(own.id, 'release')
        self.assertFalse(own.member_id)
        self.grant.active = False
        self.assertFalse(self.portal._mine())

    def test_assignment(self):
        one, two = self.shifts.create([self.vals, self.vals])
        (one | two).action_plan()
        self.assertEqual(len((one | two).filtered('member_id')), 1)
        booked = (one | two).filtered('member_id')
        self.assertFalse(((one | two) - booked)._available(self.grant))
        booked.worked = 3
        self.assertEqual((booked.hours, booked.remaining, booked.progress), (6,3,50))
        booked.action_repeat()
        next_shift = self.shifts.search([('start_at', '=', self.start+timedelta(days=7))])
        self.assertEqual(len(next_shift), 1)
        self.assertEqual(next_shift.state, 'draft')
        self.assertEqual(next_shift.worked, 0)
        booked.action_cancel()
        ((one | two) - booked).action_plan()
        self.assertEqual(((one | two) - booked).member_id, self.grant)

    def test_package_boundary(self):
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.shifts.create(dict(self.vals, package_id=self.b.id, member_id=self.grant.id))
        self.project.workspace_id.enabled = False
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self.shifts.create(self.vals)

    def test_views(self):
        for view in ('calendar', 'list', 'pivot', 'graph', 'form', 'search'):
            self.assertTrue(self.shifts.get_view(view_type=view)['arch'])


@tagged('post_install', '-at_install')
class TestSchedulePage(HttpCase):
    def test_my_shifts(self):
        self.authenticate('admin','admin')
        page = self.url_open('/fieldhub/schedule')
        self.assertEqual(page.status_code, 200)
        self.assertIn('Open shifts', page.text)
        page = self.url_open('/fieldhub/plan')
        self.assertEqual(page.status_code, 200)
        self.assertIn('Weekly timeline', page.text)
