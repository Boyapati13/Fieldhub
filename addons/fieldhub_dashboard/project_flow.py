from odoo import api, fields, models
from odoo.exceptions import AccessError


class Project(models.Model):
    _inherit = 'project.project'
    fh_boq_count = fields.Integer(compute='_fh_flow')
    fh_document_count = fields.Integer(compute='_fh_flow')
    fh_log_count = fields.Integer(compute='_fh_flow')
    fh_request_count = fields.Integer(compute='_fh_flow')
    fh_item_count = fields.Integer(compute='_fh_flow')
    fh_claim_count = fields.Integer(compute='_fh_flow')
    fh_linked = fields.Boolean(compute='_fh_flow')
    fh_next = fields.Char(compute='_fh_flow')

    def _fh_count(self, model, domain):
        return self.env[model].search_count(domain) if self.env[model].has_access('read') else 0

    @api.depends_context('uid')
    def _fh_flow(self):
        for p in self:
            path = [('project_id', '=', p.id)]
            linked = [('project_id.native_id', '=', p.id)]
            p.fh_boq_count = p._fh_count('mep.boq.line', path)
            p.fh_document_count = p._fh_count('fieldhub.drawing', linked + [('status', '=', 'current')])
            p.fh_log_count = p._fh_count('mep.site.capture', path)
            p.fh_request_count = p._fh_count('mep.material.request', path)
            p.fh_item_count = p._fh_count('fieldhub.site.record', linked + [('state', 'in', ['draft', 'open', 'answered'])])
            p.fh_claim_count = p._fh_count('mep.ra.bill', path)
            p.fh_linked = bool(p._fh_count('fieldhub.work.package', linked))
            if not p.fh_linked and not p.fh_boq_count:
                p.fh_next = False
            elif not p.fh_boq_count:
                p.fh_next = self.env._('Next: upload the BOQ, so progress and claims have values.')
            elif not p.fh_document_count:
                p.fh_next = self.env._('Next: add the drawings and method statements.')
            elif not p.fh_log_count:
                p.fh_next = self.env._('Next: record the first daily log from site.')
            elif not p.fh_claim_count:
                p.fh_next = self.env._('Next: raise the first progress claim when work is installed.')
            else:
                p.fh_next = self.env._('Running: keep daily logs up to date and claim monthly.')

    def _fh_open(self, model, name, domain, context, empty_form=False):
        self.ensure_one()
        self.check_access('read')
        if not self.env[model].has_access('read'):
            raise AccessError(self.env._('Your role does not include this step.'))
        # With nothing recorded yet, go straight to a filled-in new form.
        new = empty_form and self.env[model].has_access('create') and not self.env[model].search_count(domain)
        return {'type': 'ir.actions.act_window', 'name': name, 'res_model': model, 'domain': domain,
                'context': context, 'view_mode': 'form' if new else 'list,form',
                'views': [(False, 'form')] if new else [(False, 'list'), (False, 'form')]}

    def _fh_packages(self):
        return self.env['fieldhub.work.package'].search([('project_id.native_id', '=', self.id)], limit=1).id

    def action_fh_boq(self):
        self.ensure_one()
        if not self.fh_boq_count and self.env['mep.boq.import'].has_access('create'):
            return {'type': 'ir.actions.act_window', 'name': self.env._('Upload BOQ'), 'res_model': 'mep.boq.import',
                    'view_mode': 'form', 'views': [(False, 'form')], 'target': 'new',
                    'context': {'default_project_id': self.id}}
        return self._fh_open('mep.boq.line', 'BOQ', [('project_id', '=', self.id)], {'default_project_id': self.id})

    def action_fh_documents(self):
        return self._fh_open('fieldhub.drawing', self.env._('Documents'), [('project_id.native_id', '=', self.id)],
                             {'default_package_id': self._fh_packages()}, True)

    def action_fh_logs(self):
        return self._fh_open('mep.site.capture', self.env._('Daily log'), [('project_id', '=', self.id)],
                             {'default_project_id': self.id}, True)

    def action_fh_requests(self):
        return self._fh_open('mep.material.request', self.env._('Material requests'), [('project_id', '=', self.id)],
                             {'default_project_id': self.id}, True)

    def action_fh_items(self):
        return self._fh_open('fieldhub.site.record', self.env._('Site items'), [('project_id.native_id', '=', self.id)],
                             {'default_package_id': self._fh_packages()})

    def action_fh_claims(self):
        return self._fh_open('mep.ra.bill', self.env._('Progress claims'), [('project_id', '=', self.id)],
                             {'default_project_id': self.id, 'default_partner_id': self.partner_id.id}, True)
