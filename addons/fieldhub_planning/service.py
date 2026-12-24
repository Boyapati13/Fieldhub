# SPDX-License-Identifier: LGPL-3.0-or-later
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

# Response time in hours by task priority.
RESPONSE_HOURS = {'0': 72, '1': 24, '2': 8, '3': 4}
SIGNED = {'fh_work_report', 'fh_signature', 'fh_signed_name'}


class ServiceTask(models.Model):
    _inherit = 'project.task'
    fh_service = fields.Boolean('Service job', copy=False)
    fh_address = fields.Char('Service address')
    fh_work_report = fields.Text('Work report', copy=False)
    fh_signature = fields.Image('Customer signature', max_width=1024, max_height=512, copy=False)
    fh_signed_name = fields.Char('Signed by', copy=False)
    fh_completed = fields.Datetime('Completed on', readonly=True, copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        if any('fh_completed' in v for v in vals_list) or 'default_fh_completed' in self.env.context:
            raise AccessError(self.env._('Use Complete job.'))
        tasks = super().create(vals_list)
        tasks.filtered(lambda t: t.sudo().fh_ticket and not t.date_deadline)._set_response_time()
        return tasks

    def write(self, vals):
        if not self.env.su:
            if 'fh_completed' in vals:
                raise AccessError(self.env._('Use Complete job.'))
            if SIGNED & vals.keys() and any(t.sudo().fh_completed for t in self):
                raise UserError(self.env._('A signed job report cannot be changed.'))
        result = super().write(vals)
        if vals.get('fh_ticket'):
            self.filtered(lambda t: not t.date_deadline)._set_response_time()
        return result

    def _set_response_time(self):
        for task in self:
            task.date_deadline = fields.Datetime.now() + timedelta(hours=RESPONSE_HOURS.get(task.priority, 72))

    def action_as_job(self):
        self.check_access('write')
        self.write({'fh_service': True})

    def action_complete_job(self):
        self.ensure_one()
        self.check_access('write')
        task = self.sudo()
        if not task.fh_service or task.fh_completed:
            raise UserError(self.env._('This job cannot be completed.'))
        if not ((task.fh_work_report or '').strip() and (task.fh_signed_name or '').strip() and task.fh_signature):
            raise ValidationError(self.env._('Add the work report, the customer name and signature.'))
        values = {'fh_completed': fields.Datetime.now(), 'state': '1_done'}
        if task.fh_ticket:
            values['fh_ticket_state'] = 'resolved'
        task.write(values)

    def action_book_visit(self):
        self.ensure_one()
        self.check_access('write')
        partners = self.user_ids.partner_id | self.partner_id
        return {'type': 'ir.actions.act_window', 'res_model': 'calendar.event', 'view_mode': 'form',
                'views': [(False, 'form')], 'target': 'new', 'context': {
                    'default_name': self.name, 'default_res_model_id': self.env['ir.model']._get_id('project.task'),
                    'default_res_id': self.id, 'default_location': self.fh_address,
                    'default_partner_ids': partners.ids}}
