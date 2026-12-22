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

    def test_project_controls(self):
        self.project.write(dict(expected_cost=50, expected_revenue=90))
        if not self.project.native_id.account_id:
            self.project.native_id.sudo()._create_analytic_account()
        self.env['account.analytic.line'].sudo().create([
            {'name': 'x', 'account_id': self.project.native_id.account_id.id, 'amount': a} for a in (-55, 90)])
        self.assertEqual(self.project.margin_variance, -5)
        project = self.project.native_id
        project.write({'allow_task_dependencies': True})
        tasks = self.env['project.task'].sudo()
        first = tasks.create(dict(name='Frame', project_id=project.id, date_deadline=self.start+timedelta(days=2)))
        second = tasks.create(dict(name='Paint', project_id=project.id, fh_start=self.start,
            date_deadline=self.start+timedelta(hours=3), depend_on_ids=[Command.link(first.id)]))
        second.action_align_dependencies()
        self.assertEqual(second.fh_start, first.date_deadline)
        self.assertEqual(second.date_deadline, first.date_deadline + timedelta(hours=3))
        second.action_as_ticket()
        self.assertTrue(second.fh_ticket)

    def test_draft_sync(self):
        from zoneinfo import ZoneInfo
        from uuid import uuid4
        zone = ZoneInfo('Europe/Malta')
        data = dict(id='', key=str(uuid4()), name='Wall survey', package=self.a.id,
                    role='employee', start='2030-07-08T09:00', hours=4)
        self.shifts._save_drafts([data], zone)
        self.shifts._save_drafts([data], zone)
        row = self.shifts.search([('edit_key','=',data['key'])])
        self.assertEqual(len(row), 1)
        self.assertEqual(row.start_at.hour, 7)
        edit = dict(data, key=str(uuid4()), id=row.id, version=row.write_date.isoformat(), hours=5)
        self.shifts._save_drafts([edit], zone)
        self.assertEqual(row.hours, 5)
        with self.assertRaises(ValidationError):
            self.shifts._save_drafts([dict(edit,key=str(uuid4()),version='stale')], zone)
        with self.assertRaises(AccessError):
            self.portal._save_drafts([dict(data,key=str(uuid4()))], zone)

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

    def test_planner_browser(self):
        self.browser_js('/fieldhub/plan', """
            const editor = document.querySelector('#fh-editor');
            if (!editor || document.querySelectorAll('#fh-board [data-day]').length !== 7 ||
                    !document.querySelector('[data-worker="0"]') ||
                    !editor.querySelector('[name="package"]')) {
                throw new Error('Planning controls missing');
            }
            const changed = document.querySelector('#fh-change');
            changed.addEventListener('submit', event => event.preventDefault());
            const board = document.querySelector('#fh-board');
            const bar = document.createElement('div');
            bar.setAttribute('draggable', 'true');
            bar.dataset.shift = '55';
            board.append(bar);
            const transfer = new DataTransfer();
            bar.dispatchEvent(new DragEvent('dragstart', {bubbles:true, dataTransfer:transfer}));
            board.querySelector('[data-worker="0"]').dispatchEvent(new DragEvent('drop', {bubbles:true, dataTransfer:transfer}));
            if (changed.elements.namedItem('shift').value !== '55' ||
                changed.elements.namedItem('command').value !== 'assign') throw new Error('Draft drag failed');
            Object.defineProperty(navigator, 'onLine', {configurable:true, value:false});
            editor.elements.namedItem('package').add(new Option('Test package', '1', true, true));
            editor.elements.namedItem('title').value = 'Test';
            editor.elements.namedItem('start').value = '2030-07-08T09:00';
            editor.requestSubmit();
            if (document.querySelectorAll('#fh-queue li').length !== 1) throw new Error('Offline draft missing');
            document.querySelector('#fh-queue button').click();
            delete navigator.onLine;
            console.log('test successful');
        """, login='admin', ready="document.readyState === 'complete' && document.querySelector('#fh-board') !== null")
