# SPDX-License-Identifier: LGPL-3.0-or-later
import hashlib
import secrets
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError

ROLES = [('manager','Manager'), ('employee','Employee'), ('client','Client'),
         ('subcontractor','Subcontractor'), ('engineer','Engineer'), ('architect','Architect'),
         ('supplier','Supplier')]
EXTERNAL = {'client','subcontractor','engineer','architect','supplier'}

class Workspace(models.Model):
    _name = 'fieldhub.workspace'
    _description = 'FieldHub company access registry'
    name = fields.Char(required=True)
    company_id = fields.Many2one('res.company', required=True, ondelete='restrict')
    enabled = fields.Boolean(default=False)
    admin_ids = fields.Many2many('res.users', string='Company administrators')

class Project(models.Model):
    _name = 'fieldhub.secure.project'
    _description = 'Restricted project'
    name = fields.Char(required=True)
    workspace_id = fields.Many2one('fieldhub.workspace', required=True, ondelete='restrict')

class Package(models.Model):
    _name = 'fieldhub.work.package'
    _description = 'Restricted work package'
    name = fields.Char(required=True)
    project_id = fields.Many2one('fieldhub.secure.project', required=True, ondelete='restrict')
    workspace_id = fields.Many2one(related='project_id.workspace_id', store=True)

class Membership(models.Model):
    _name = 'fieldhub.membership'
    _description = 'Explicit project authorization'
    project_id = fields.Many2one('fieldhub.secure.project', required=True, ondelete='cascade')
    workspace_id = fields.Many2one(related='project_id.workspace_id', store=True)
    user_id = fields.Many2one('res.users', required=True, ondelete='cascade')
    role = fields.Selection(ROLES, required=True)
    authority_level = fields.Integer(default=9, required=True)
    package_ids = fields.Many2many('fieldhub.work.package')
    active = fields.Boolean(default=True)
    expires_at = fields.Datetime()
    @api.constrains('authority_level','package_ids','project_id','role','user_id')
    def _validate_scope(self):
        for rec in self:
            if not 1 <= rec.authority_level <= 9:
                raise ValidationError('Authority must be between 1 and 9.')
            if any(p.project_id != rec.project_id for p in rec.package_ids):
                raise ValidationError('Work packages must belong to the assigned project.')
            if rec.role in EXTERNAL and not rec.user_id.share:
                raise ValidationError('External membership requires a portal account.')

class Invitation(models.Model):
    _name = 'fieldhub.invitation'
    _description = 'Single-use project invitation'
    project_id = fields.Many2one('fieldhub.secure.project', required=True, ondelete='cascade')
    workspace_id = fields.Many2one(related='project_id.workspace_id', store=True)
    user_id = fields.Many2one('res.users', required=True, ondelete='cascade')
    role = fields.Selection(ROLES, required=True)
    package_ids = fields.Many2many('fieldhub.work.package')
    token_digest = fields.Char(readonly=True, copy=False, groups='base.group_system')
    expires_at = fields.Datetime(readonly=True, copy=False)
    consumed = fields.Boolean(default=False, readonly=True, copy=False)

    def issue(self):
        self.ensure_one()
        self.check_access('write')
        if not self.workspace_id.enabled:
            raise AccessError('Workspace disabled.')
        if any(p.project_id != self.project_id for p in self.package_ids):
            raise ValidationError('Invalid package scope.')
        token = secrets.token_urlsafe(32)
        self.sudo().write({'token_digest': hashlib.sha256(token.encode()).hexdigest(),
                           'expires_at': fields.Datetime.now() + timedelta(hours=24),
                           'consumed': False})
        return token

    @api.model
    def _redeem(self, token, user):
        digest = hashlib.sha256(token.encode()).hexdigest()
        self.env.cr.execute('SELECT id FROM fieldhub_invitation WHERE token_digest = %s FOR UPDATE', [digest])
        row = self.env.cr.fetchone()
        if not row:
            raise AccessError('Invalid invitation.')
        rec = self.sudo().browse(row[0])
        rec.invalidate_recordset()
        if rec.consumed or rec.user_id != user or not rec.expires_at or rec.expires_at <= fields.Datetime.now() or not rec.workspace_id.enabled:
            raise AccessError('Invalid invitation.')
        self.env['fieldhub.membership'].sudo().create({
            'project_id': rec.project_id.id, 'user_id': user.id, 'role': rec.role,
            'package_ids': [(6, 0, rec.package_ids.ids)], 'authority_level': 9})
        rec.consumed = True
