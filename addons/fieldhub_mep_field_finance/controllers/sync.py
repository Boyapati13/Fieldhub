from odoo import http
from odoo.http import request
from odoo.addons.fieldhub_access.models.policy import TRADES
from odoo.tools import file_open
from werkzeug.exceptions import Forbidden


class MepSync(http.Controller):
    @http.route('/mep/sync', type='jsonrpc', auth='user', methods=['POST'])
    def sync(self, records):
        env = request.env
        if not isinstance(records, list) or len(records) > 100:
            return []
        results = []
        for data in records:
            kind = data.get('kind') if isinstance(data, dict) else None
            if kind in ('delivery_sign', 'material_request'):
                results.append(env['mep.material.request']._sync_one(kind, data))
            else:
                results += env['mep.site.capture']._sync_batch([data])
        return results

    @http.route('/mep/delivery/sign', type='jsonrpc', auth='user', methods=['POST'])
    def sign(self, record):
        return request.env['mep.material.request']._sync_one('delivery_sign', record)

    @http.route('/mep/site/data', type='jsonrpc', auth='user', methods=['POST'])
    def data(self):
        env, user = request.env, request.env.user
        if not user.has_group('fieldhub_mep_field_finance.group_mep_field_user'):
            raise Forbidden()
        projects = env['project.project'].sudo().search([('mep_user_ids', 'in', user.ids),
                                                        ('company_id', 'in', env.companies.ids + [False])])
        pickings = env['stock.picking'].sudo().search([('mep_request_id.project_id', 'in', projects.ids),
                                                      ('state', '=', 'done'), ('mep_signed_pdf', '=', False)])
        products = env['product.product'].sudo().search(
            [('type', '=', 'consu'), ('company_id', 'in', env.companies.ids + [False])], limit=1000)
        return {'trades': TRADES, 'projects': [[p.id, p.name] for p in projects],
                'products': [[p.id, p.display_name] for p in products],
                'deliveries': [{'id': p.id, 'name': p.name, 'project': p.mep_request_id.project_id.name,
                                'lines': [[l.id, l.product_id.display_name, l.quantity]
                                          for l in p.move_ids.move_line_ids]} for p in pickings]}

    @http.route('/mep/delivery/<int:picking_id>/pdf', type='http', auth='user')
    def pdf(self, picking_id):
        picking = request.env['stock.picking'].browse(picking_id)._mep_check_technician()
        return request.make_response(picking.mep_signed_pdf.raw.content, [('Content-Type', 'application/pdf')])

    @http.route('/mep/site', type='http', auth='user')
    def page(self):
        return self._static('site.html', 'text/html; charset=utf-8')

    @http.route('/mep/sw.js', type='http', auth='public')
    def worker(self):
        return self._static('sw.js', 'application/javascript')

    def _static(self, name, mimetype):
        with file_open('fieldhub_mep_field_finance/static/' + name) as handle:
            return request.make_response(handle.read(), [('Content-Type', mimetype), ('Service-Worker-Allowed', '/mep/')])
