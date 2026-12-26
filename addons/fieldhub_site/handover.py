# SPDX-License-Identifier: LGPL-3.0-or-later
import csv
import io
import zipfile

from werkzeug.exceptions import Forbidden

from odoo import http, models
from odoo.http import request
from odoo.http.stream import content_disposition


class Handover(http.Controller):
    @http.route('/fieldhub/handover/<int:project_id>', type='http', auth='user')
    def pack(self, project_id):
        env = request.env
        if not env.user.has_group('fieldhub_access.group_company_admin'):
            raise Forbidden()
        project = env['fieldhub.secure.project'].search([('id', '=', project_id)])
        if not project:
            raise Forbidden()
        records = env['fieldhub.site.record'].search([('project_id', '=', project.id), ('state', '!=', 'void')])
        drawings = env['fieldhub.drawing'].search([('project_id', '=', project.id), ('status', '=', 'current')])
        out = io.BytesIO()
        # Spreadsheet programs run cells that start like formulas, so neutralise them.
        safe = lambda v: "'%s" % v if str(v).startswith(('=', '+', '-', '@', '\t', '\r')) else v
        with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as pack:
            def sheet(name, header, rows):
                text = io.StringIO()
                csv.writer(text).writerows([header] + [[safe(v) for v in row] for row in rows])
                pack.writestr(name, text.getvalue())

            sheet('registers.csv', ['Reference', 'Type', 'Subject', 'Trade', 'Status', 'Outcome', 'Closed'],
                  [[r.reference, r.kind, r.name, r.trade, r.state, r.outcome or '', r.closed_on or ''] for r in records])
            sheet('open-items.csv', ['Reference', 'Subject', 'Status'],
                  [[r.reference, r.name, r.state] for r in records if r.state != 'closed' and r.kind != 'diary'])
            sheet('inspection-results.csv', ['Inspection', 'Check', 'Criterion', 'Reading', 'Result'],
                  [[r.reference, c.name, c.criterion or '', c.reading or '', c.result or '']
                   for r in records if r.kind == 'inspection' for c in r.check_ids])
            sheet('drawings.csv', ['Number', 'Title', 'Revision', 'File'],
                  [[d.number, d.title, d.revision, 'yes' if d.attachment else 'MISSING'] for d in drawings])
            for name, header, rows in project._handover_sheets():
                sheet(name, header, rows)
            for drawing in drawings.filtered('attachment'):
                name = '%s-%s-%s-%s' % (drawing.id, drawing.number, drawing.revision,
                                        drawing.attachment_name or 'file')
                pack.writestr('drawings/' + name.replace('/', '_').replace('\\', '_'), drawing.attachment.content)
        return request.make_response(out.getvalue(), [
            ('Content-Type', 'application/zip'),
            ('Content-Disposition', content_disposition('handover-%s.zip' % project.id))])


class SecureProject(models.Model):
    _inherit = 'fieldhub.secure.project'

    def _handover_sheets(self):
        """Extra (file name, header, rows) from other modules."""
        return []
