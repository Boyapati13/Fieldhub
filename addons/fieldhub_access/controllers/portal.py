# SPDX-License-Identifier: LGPL-3.0-or-later
from odoo import fields, http
from odoo.http import request

class FieldHubPortal(http.Controller):
    @http.route('/fieldhub/projects', type='http', auth='user', methods=['GET'])
    def projects(self):
        grants = request.env['fieldhub.membership'].sudo().search([
            ('user_id','=',request.env.uid), ('active','=',True),
            ('workspace_id.enabled','=',True), '|', ('expires_at','=',False),
            ('expires_at','>',fields.Datetime.now())])
        return request.make_json_response({'projects': [
            {'id': g.project_id.id, 'name': g.project_id.name, 'role': g.role,
             'packages': [{'id': p.id, 'name': p.name} for p in g.package_ids
                          if p.project_id == g.project_id]} for g in grants]})

    @http.route('/fieldhub/invitations/accept', type='http', auth='user', methods=['POST'], csrf=True)
    def accept(self, token=None, **kw):
        if not token or len(token) > 256:
            return request.make_json_response({'error':'Invalid invitation'}, status=400)
        request.env['fieldhub.invitation']._redeem(token, request.env.user)
        return request.redirect('/fieldhub/projects')
