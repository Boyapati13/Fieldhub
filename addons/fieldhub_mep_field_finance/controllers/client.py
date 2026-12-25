from werkzeug.exceptions import NotFound

from odoo import http
from odoo.http import request


class ClientPortal(http.Controller):
    def _projects(self):
        """Only shared projects whose client is this user's own company or contact."""
        partner = request.env.user.partner_id.commercial_partner_id
        return request.env['project.project'].sudo().search(
            [('mep_client_portal', '=', True), ('partner_id', 'child_of', partner.ids)])

    def _project(self, project_id):
        project = self._projects().filtered(lambda p: p.id == project_id)
        if not project:
            raise NotFound()
        return project

    def _captures(self, project):
        return request.env['mep.site.capture'].sudo().search(
            [('project_id', '=', project.id), ('client_shared', '=', True)], limit=50)

    @http.route('/my/construction', type='http', auth='user', website=True)
    def index(self):
        return request.render('fieldhub_mep_field_finance.client_projects', {'projects': self._projects()})

    @http.route('/my/construction/<int:project_id>', type='http', auth='user', website=True)
    def project(self, project_id):
        project = self._project(project_id)
        env = request.env
        orders = env['sale.order'].sudo().search(
            [('project_id', '=', project.id), ('mep_variation_id', '!=', False), ('state', '!=', 'cancel')])
        claims = env['mep.ra.bill'].sudo().search([('project_id', '=', project.id)]).invoice_id
        releases = env['mep.retention.ledger'].sudo().search([('project_id', '=', project.id)]).release_invoice_id
        partner = env.user.partner_id.commercial_partner_id
        invoices = (claims | releases).filtered(
            lambda m: m.state == 'posted' and m.partner_id.commercial_partner_id == partner)
        return request.render('fieldhub_mep_field_finance.client_project', {
            'project': project, 'captures': self._captures(project), 'orders': orders, 'invoices': invoices})

    @http.route('/my/construction/<int:project_id>/photo/<int:capture_id>/<int:photo_id>', type='http',
                auth='user', website=True)
    def photo(self, project_id, capture_id, photo_id):
        capture = self._captures(self._project(project_id)).filtered(lambda c: c.id == capture_id)
        photo = capture.photo_ids.filtered(lambda a: a.id == photo_id)
        if not photo:
            raise NotFound()
        return request.make_response(photo.raw.content, [('Content-Type', 'image/jpeg'),
                                                         ('Cache-Control', 'private, max-age=600'),
                                                         ('X-Content-Type-Options', 'nosniff')])
