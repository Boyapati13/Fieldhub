from odoo import http
from odoo.http import request


class MepSync(http.Controller):
    @http.route('/mep/sync', type='jsonrpc', auth='user', methods=['POST'])
    def sync(self, records):
        return request.env['mep.site.capture']._sync_batch(records)
