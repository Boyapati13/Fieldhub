# SPDX-License-Identifier: LGPL-3.0-or-later
from odoo import fields, http
from odoo.exceptions import AccessError, ValidationError
from odoo.http import request


class Schedule(http.Controller):
    @http.route('/fieldhub/schedule', type='http', auth='user', methods=['GET'])
    def schedule(self, **kw):
        items = []
        for s, grant in request.env['fieldhub.shift']._mine():
            items.append(dict(id=s.id, name=s.name, site=s.site, package=s.package_id.name,
                              project=s.project_id.name, start=fields.Datetime.context_timestamp(request.env.user, s.start_at).strftime('%a %d %b %Y %H:%M %Z'),
                              hours=s.hours, assigned=bool(s.member_id), future=s.start_at > fields.Datetime.now()))
        response = request.render('fieldhub_planning.schedule_page', dict(items=items, failed=kw.get('failed')))
        response.headers['Cache-Control'] = 'private, no-store'
        return response

    @http.route('/fieldhub/schedule/change', type='http', auth='user', methods=['POST'], csrf=True)
    def change(self, shift='', action='', **kw):
        try:
            with request.env.cr.savepoint():
                request.env['fieldhub.shift']._respond(int(shift), action)
        except (ValueError, AccessError, ValidationError):
            return request.redirect('/fieldhub/schedule?failed=1')
        return request.redirect('/fieldhub/schedule')
