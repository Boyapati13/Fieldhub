import base64
import io

from PIL import Image

from odoo import Command, fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestServices(TransactionCase):
    def test_ticket_to_signed_job(self):
        user = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Engineer', 'login': 'engineer',
            'group_ids': [Command.set([self.env.ref('project.group_project_user').id,
                                       self.env.ref('hr_timesheet.group_hr_timesheet_user').id])]})
        project = self.env['project.project'].create({'name': 'Maintenance', 'privacy_visibility': 'employees'})
        task = self.env['project.task'].with_user(user).create(
            {'name': 'No cooling', 'project_id': project.id, 'priority': '2', 'user_ids': [Command.set(user.ids)]})
        task.action_as_ticket()
        hours = (task.date_deadline - fields.Datetime.now()).total_seconds() / 3600
        self.assertAlmostEqual(hours, 8, delta=0.1)
        task.action_as_job()
        with self.assertRaises(ValidationError):
            task.action_complete_job()
        image = io.BytesIO()
        Image.new('RGB', (40, 20)).save(image, 'PNG')
        task.write({'fh_work_report': 'Replaced capacitor', 'fh_signed_name': 'Client',
                    'fh_signature': base64.b64encode(image.getvalue()).decode()})
        task.action_complete_job()
        self.assertEqual((task.state, task.fh_ticket_state), ('1_done', 'resolved'))
        with self.assertRaises(UserError):
            task.write({'fh_work_report': 'Changed'})
        booking = task.action_book_visit()['context']
        self.assertEqual(booking['default_res_id'], task.id)
        event = self.env['calendar.event'].with_user(user).with_context(**booking).create(
            {'start': '2026-12-28 08:00:00', 'stop': '2026-12-28 09:00:00'})
        self.assertEqual((event.res_model, event.res_id), ('project.task', task.id))
        menus = self.env['ir.ui.menu'].with_user(user)._visible_menu_ids()
        for name in ('svc_tickets', 'svc_jobs', 'svc_appointments', 'svc_timesheets'):
            self.assertIn(self.env.ref('fieldhub_planning.%s' % name).id, menus)
