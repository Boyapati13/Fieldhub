# SPDX-License-Identifier: LGPL-3.0-or-later
from odoo import http
from odoo.http import request
from odoo.exceptions import AccessError, ValidationError
from ..models.policy import ROLES


class FieldHubPortal(http.Controller):
    @http.route(['/fieldhub', '/fieldhub/projects'], type='http', auth='user', methods=['GET'], website=True)
    def projects(self, **kw):
        grants = request.env['fieldhub.membership']._current()
        cards = []
        for g in grants:
            packages = []
            for p in g.package_ids:
                if not g._authorize(p, 'view'):
                    continue
                approve = g._authorize(p, 'approve')
                domain = [('package_id', '=', p.id)]
                if not approve:
                    domain.append(('author_id', '=', request.env.uid))
                entries = request.env['fieldhub.submission'].sudo().search(domain, order='id desc')
                packages.append(dict(id=p.id, name=p.name, brief=p.brief, submit=g._authorize(p, 'submit'),
                    entries=[dict(id=e.id, note=e.note, approved=bool(e.approved_by),
                        review=approve and e.author_id.id != request.env.uid) for e in entries]))
            cards.append(dict(name=g.project_id.name, company=g.workspace_id.name,
                              role=dict(ROLES)[g.role], packages=packages))
        response = request.render('fieldhub_access.workspace', dict(cards=cards, failed=kw.get('failed')))
        response.headers['Cache-Control'] = 'private, no-store'
        return response

    @http.route('/fieldhub/invitations/accept', type='http', auth='user', methods=['POST'], csrf=True, website=True)
    def accept(self, **kw):
        code = request.httprequest.form.get('token', '').strip()
        try:
            with request.env.cr.savepoint():
                if len(code) != 43:
                    raise AccessError('Invalid code.')
                request.env['fieldhub.invitation']._redeem(code)
        except (AccessError, ValidationError):
            return request.redirect('/fieldhub?failed=1')
        return request.redirect('/fieldhub')

    @http.route('/fieldhub/work', type='http', auth='user', methods=['POST'], csrf=True, website=True)
    def work(self, package='', action='', note='', item='0', **kw):
        try:
            with request.env.cr.savepoint():
                request.env['fieldhub.submission']._perform(int(package), action, note, int(item))
        except (ValueError, AccessError, ValidationError):
            return request.redirect('/fieldhub?failed=1')
        return request.redirect('/fieldhub')
