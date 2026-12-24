# SPDX-License-Identifier: LGPL-3.0-or-later
from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError
from odoo.addons.fieldhub_access.models.policy import TRADES

SYSTEM = {'status', 'superseded_by'}


class Drawing(models.Model):
    _name = 'fieldhub.drawing'
    _inherit = 'fieldhub.scoped'
    _description = 'Project document revision'
    _rec_name = 'number'
    _order = 'number, id desc'

    package_id = fields.Many2one('fieldhub.work.package', required=True, ondelete='restrict', index=True)
    project_id = fields.Many2one(related='package_id.project_id', store=True, index=True)
    workspace_id = fields.Many2one(related='package_id.workspace_id', store=True)
    category = fields.Selection([('drawing', 'Drawing'), ('contract', 'Contract'), ('specification', 'Specification'),
                                 ('method', 'Method statement / risk assessment'), ('certificate', 'Certificate'),
                                 ('manual', 'O&M manual'), ('correspondence', 'Correspondence'),
                                 ('photo', 'Photo'), ('other', 'Other')], default='drawing', required=True)
    number = fields.Char(required=True)
    title = fields.Char(required=True)
    discipline = fields.Selection(TRADES, required=True, default='mechanical')
    revision = fields.Char(required=True)
    issued_on = fields.Date(required=True, default=fields.Date.context_today)
    status = fields.Selection([('current', 'Current'), ('superseded', 'Superseded')],
                              default='current', required=True, readonly=True, copy=False)
    superseded_by = fields.Many2one('fieldhub.drawing', readonly=True, copy=False, ondelete='restrict')
    attachment = fields.Binary(attachment=True, string='File')
    attachment_name = fields.Char()
    notes = fields.Text()

    _current = models.UniqueIndex("(package_id, number) WHERE status = 'current'",
                                  'This drawing already has a current revision.')

    @api.model_create_multi
    def create(self, vals_list):
        if any(SYSTEM & v.keys() for v in vals_list) or any('default_%s' % f in self.env.context for f in SYSTEM):
            raise AccessError(self.env._('Revision status is set automatically.'))
        records = self.browse()
        for vals in vals_list:
            vals = dict(vals, number=(vals.get('number') or '').strip().upper(),
                        revision=(vals.get('revision') or '').strip().upper())
            if not vals['number'] or not vals['revision']:
                raise ValidationError(self.env._('Enter the drawing number and revision.'))
            same = self.sudo().search([('package_id', '=', vals.get('package_id')), ('number', '=', vals['number'])])
            if vals['revision'] in same.mapped('revision'):
                raise ValidationError(self.env._('That revision is already registered.'))
            old = same.filtered(lambda d: d.status == 'current').with_env(self.env)
            if old:
                old.check_access('write')
                old._check_workspace()
                super(Drawing, old).write({'status': 'superseded'})
                old.flush_recordset()
            new = super().create([vals])
            if old:
                super(Drawing, old).write({'superseded_by': new.id})
            records |= new
        return records

    def write(self, vals):
        if (SYSTEM | {'package_id', 'number', 'revision'}) & vals.keys():
            raise AccessError(self.env._('Register a new revision instead.'))
        if any(d.status == 'superseded' for d in self):
            raise AccessError(self.env._('Superseded revisions are locked.'))
        return super().write(vals)
