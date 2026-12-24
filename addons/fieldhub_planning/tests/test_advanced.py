from datetime import datetime, time, timedelta

from odoo import Command, fields
from odoo.exceptions import ValidationError
from odoo.tests import HttpCase, TransactionCase, tagged


def setup_plan(case):
    env = case.env
    company = env.company
    case.admin = env['res.users'].with_context(no_reset_password=True).create({
        'name': 'Planner', 'login': 'planner', 'password': 'planner-pass-123', 'tz': 'UTC',
        'group_ids': [Command.set([env.ref('fieldhub_access.group_company_admin').id,
                                   env.ref('project.group_project_manager').id])]})
    workspace = env['fieldhub.workspace'].create(dict(name='S', company_id=company.id, enabled=True,
                                                      admin_ids=[Command.link(case.admin.id)]))
    case.native = env['project.project'].create(dict(name='Block A', company_id=company.id,
                                                     privacy_visibility='followers'))
    case.project = env['fieldhub.secure.project'].create(dict(name='Block A', workspace_id=workspace.id,
                                                              native_id=case.native.id))
    case.package = env['fieldhub.work.package'].create(dict(name='HVAC', project_id=case.project.id))
    case.worker = env['res.users'].with_context(no_reset_password=True).create({
        'name': 'Fitter', 'login': 'plan-fitter', 'tz': 'UTC',
        'group_ids': [Command.set([env.ref('base.group_portal').id])]})
    case.grant = env['fieldhub.membership'].create(dict(project_id=case.project.id, user_id=case.worker.id,
        role='employee', package_ids=[Command.set(case.package.ids)]))
    case.workspace = workspace
    case.Shift = env['fieldhub.shift']


def at(days, hour=8):
    return datetime.combine(fields.Date.today() + timedelta(days=days), time(hour))


@tagged('post_install', '-at_install')
class TestPlanningAdvanced(TransactionCase):
    def setUp(self):
        super().setUp()
        setup_plan(self)

    def shift(self, days, **extra):
        return self.Shift.create(dict(dict(name='Duct', package_id=self.package.id, member_id=self.grant.id,
                                           start_at=at(days), end_at=at(days, 16)), **extra))

    def test_certificate_required(self):
        with self.assertRaises(ValidationError):
            self.shift(14, required_certificate='height')
        self.env['fieldhub.certificate'].create(dict(workspace_id=self.workspace.id, user_id=self.worker.id,
                                                     name='height', expiry=fields.Date.today() + timedelta(days=90)))
        self.assertTrue(self.shift(14, required_certificate='height'))

    def test_recurrence_is_idempotent(self):
        master = self.shift(1, recur='7')
        master.action_generate(weeks=3)
        master.action_generate(weeks=3)
        series = self.Shift.search([('series_id', '=', master.id)])
        self.assertEqual(len(series), 2)
        self.assertEqual(series.member_id, self.grant)

    def test_copy_previous_week(self):
        monday = fields.Date.today() - timedelta(days=fields.Date.today().weekday())
        start = datetime.combine(monday - timedelta(days=7), time(8))
        source = self.Shift.create(dict(name='Pipe', package_id=self.package.id, start_at=start,
                                        end_at=start + timedelta(hours=8)))
        shifts = self.Shift.with_user(self.admin)
        self.assertEqual(shifts._copy_week(), (1, 0))
        self.assertEqual(shifts._copy_week(), (0, 0))
        self.assertEqual(self.Shift.search([('copied_from_id', '=', source.id)]).start_at, start + timedelta(days=7))

    def test_timesheets_fill_worked_hours(self):
        shift = self.shift(0)
        employee = self.env['hr.employee'].create({'name': 'Fitter', 'user_id': self.worker.id})
        line = self.env['account.analytic.line'].create({'name': 'work', 'project_id': self.native.id,
            'employee_id': employee.id, 'date': fields.Date.today(), 'unit_amount': 6})
        self.assertEqual((shift.worked, shift.remaining), (6, 2))
        line.unlink()
        self.assertEqual(shift.worked, 0)


@tagged('post_install', '-at_install')
class TestPlanningTimeline(HttpCase):
    def test_move_task_and_successor(self):
        setup_plan(self)
        first, second = self.env['project.task'].create([
            {'name': n, 'project_id': self.native.id, 'fh_start': at(d), 'date_deadline': at(d + 2)}
            for n, d in (('Ducts', 0), ('Insulation', 3))])
        second.depend_on_ids = first
        self.browser_js('/fieldhub/timeline', '''(async () => {
            const wait = async (test) => { for (let i = 0; i < 80; i++) { if (test()) return; await new Promise(r => setTimeout(r, 100)); } throw new Error('timeout ' + document.body.innerText); };
            document.querySelector('.bar[data-model=task]').dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowRight'}));
            await wait(() => document.querySelector('#status').textContent === 'Saved');
            console.log('test successful');
        })().catch(e => console.error(e));''', login='planner', ready="document.querySelector('.bar') !== null")
        self.env.invalidate_all()
        self.assertEqual(first.fh_start, at(1))
        self.assertEqual(second.fh_start, first.date_deadline)
        self.assertEqual(second.date_deadline - second.fh_start, timedelta(days=2))
