# SPDX-License-Identifier: LGPL-3.0-or-later
from datetime import date, timedelta

from werkzeug.exceptions import Forbidden

from odoo import fields, http
from odoo.exceptions import ValidationError
from odoo.http import request
from odoo.tools import file_open

from .advanced import add_days

DAYS = 42


class Gantt(http.Controller):
    def _admin(self):
        if not request.env.user.has_group('fieldhub_access.group_company_admin'):
            raise Forbidden()
        return request.env

    @http.route('/fieldhub/timeline', type='http', auth='user')
    def page(self):
        self._admin()
        with file_open('fieldhub_planning/static/timeline.html') as handle:
            return request.make_response(handle.read(), [('Content-Type', 'text/html; charset=utf-8')])

    @http.route('/fieldhub/timeline/data', type='jsonrpc', auth='user', methods=['POST'])
    def data(self, project=False, start=False):
        env = self._admin()
        projects = env['fieldhub.secure.project'].search([])
        current = projects.filtered(lambda p: p.id == project)[:1] or projects[:1]
        first = date.fromisoformat(start) if start else fields.Date.context_today(env.user) - timedelta(days=7)
        first -= timedelta(days=first.weekday())
        offset = lambda moment: (fields.Datetime.context_timestamp(env.user, moment).date() - first).days
        rows = []
        tasks = env['project.task'].search([('project_id', '=', current.native_id.id)],
                                           order='fh_start, id') if current else []
        for task in tasks:
            if not (task.fh_start and task.date_deadline):
                continue
            clash = any(p.date_deadline and p.date_deadline > task.fh_start for p in task.depend_on_ids)
            rows.append({'model': 'task', 'id': task.id, 'group': 'Tasks', 'label': task.name,
                         'start': offset(task.fh_start), 'end': offset(task.date_deadline), 'clash': clash,
                         'after': ', '.join(task.depend_on_ids.mapped('name')), 'movable': True})
        shifts = env['fieldhub.shift'].search([('project_id', '=', current.id), ('state', '!=', 'cancelled')],
                                              order='worker_id, start_at') if current else []
        for shift in shifts:
            rows.append({'model': 'shift', 'id': shift.id, 'group': shift.sudo().worker_id.name or 'Open shifts',
                         'label': shift.name, 'start': offset(shift.start_at), 'end': offset(shift.end_at),
                         'clash': False, 'after': '', 'movable': shift.state == 'draft'})
        return {'projects': [[p.id, p.name] for p in projects], 'project': current.id, 'start': str(first),
                'days': DAYS, 'rows': [r for r in rows if r['end'] >= 0 and r['start'] < DAYS]}

    @http.route('/fieldhub/timeline/move', type='jsonrpc', auth='user', methods=['POST'])
    def move(self, model, record, days):
        env = self._admin()
        days = int(days)
        if not days or abs(days) > 366 or model not in ('task', 'shift'):
            raise ValidationError(env._('Invalid move.'))
        if model == 'shift':
            shift = env['fieldhub.shift'].browse(int(record))
            if shift.state != 'draft':
                raise ValidationError(env._('Only draft shifts can be moved.'))
            start = add_days(env, shift.start_at, days)
            shift.write({'start_at': start, 'end_at': start + (shift.end_at - shift.start_at)})
            return True
        task = env['project.task'].browse(int(record))
        if task.project_id not in env['fieldhub.secure.project'].search([]).native_id:
            raise Forbidden()
        task.write({'fh_start': add_days(env, task.fh_start, days),
                    'date_deadline': add_days(env, task.date_deadline, days)})
        # Push successors that would now start before their predecessor ends.
        queue, steps = [task], 0
        while queue:
            before = queue.pop(0)
            steps += 1
            if steps > 500:
                raise ValidationError(env._('Circular dependencies.'))
            for after in before.dependent_ids:
                if after.fh_start and after.date_deadline and after.fh_start < before.date_deadline:
                    delta = before.date_deadline - after.fh_start
                    after.write({'fh_start': after.fh_start + delta, 'date_deadline': after.date_deadline + delta})
                    queue.append(after)
        return True
