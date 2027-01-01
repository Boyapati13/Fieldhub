# SPDX-License-Identifier: LGPL-3.0-or-later
import hashlib
import secrets
from datetime import timedelta

from markupsafe import Markup
from odoo import api, fields, models, Command
from odoo.exceptions import AccessError, ValidationError
from odoo.tools import email_normalize
from .policy import ROLES, permitted


class Workspace(models.Model):
    _name = 'fieldhub.workspace'
    _description = 'Company access'
    name = fields.Char(required=True)
    company_id = fields.Many2one('res.company', required=True, ondelete='restrict')
    enabled = fields.Boolean(default=False)
    admin_ids = fields.Many2many('res.users', string='Company administrators')
    plan = fields.Char(required=True, default='Standard')
    valid_until = fields.Datetime()
    _one_company = models.Constraint('UNIQUE(company_id)', 'Company already registered.')

    @api.constrains('admin_ids', 'company_id')
    def _admins(self):
        for w in self:
            for u in w.admin_ids:
                if u.share or w.company_id not in u.company_ids or not u.sudo().has_group('fieldhub_access.group_company_admin'):
                    raise ValidationError('Assign an internal company administrator with access to this company.')

    def write(self, vals):
        if 'company_id' in vals:
            raise AccessError('Company identity is permanent.')
        return super().write(vals)


class Scoped(models.AbstractModel):
    _name = 'fieldhub.scoped'
    _description = 'Fixed project boundaries'

    def write(self, vals):
        self._check_workspace()
        if {'company_id', 'project_id', 'workspace_id', 'native_id', 'user_id'} & vals.keys():
            raise AccessError('Revoke and recreate to change scope.')
        return super().write(vals)

    def _check_workspace(self):
        for rec in self:
            w = rec.sudo().workspace_id
            if not w.enabled or (w.valid_until and w.valid_until <= fields.Datetime.now()):
                raise AccessError('Inactive workspace.')
            if not self.env.su and not self.env.user.has_group('fieldhub_access.group_master'):
                if (self.env.uid not in w.admin_ids.ids or w.company_id.id not in self.env.companies.ids
                        or not self.env.user.has_group('fieldhub_access.group_company_admin')):
                    raise AccessError('Company administration required.')

    @api.model_create_multi
    def create(self, vals_list):
        if self._fields['workspace_id'].related:
            # Always derive the company from the project, even for direct ORM calls.
            if any('workspace_id' in vals for vals in vals_list) or 'default_workspace_id' in self.env.context:
                raise AccessError('Workspace is derived from the project.')
        records = super().create(vals_list)
        records._check_workspace()
        return records


class Project(models.Model):
    _name = 'fieldhub.secure.project'
    _inherit = 'fieldhub.scoped'
    _description = 'Project workspace'
    name = fields.Char(required=True)
    workspace_id = fields.Many2one('fieldhub.workspace', required=True, ondelete='restrict')
    native_id = fields.Many2one('project.project', required=True, ondelete='restrict')
    _unique_project = models.Constraint('UNIQUE(native_id)', 'Project already linked.')
    has_staff_grant = fields.Boolean(compute='_compute_staff_grant', search='_search_staff_grant')

    def _staff_projects(self):
        # Office and site staff only: portal accounts never read the native project.
        if self.env.user.share:
            return self.browse()
        return self.env['fieldhub.membership']._current().project_id

    @api.depends_context('uid', 'allowed_company_ids')
    def _compute_staff_grant(self):
        mine = self._staff_projects()
        for project in self:
            project.has_staff_grant = project in mine

    def _search_staff_grant(self, operator, value):
        if operator != 'in':
            return NotImplemented
        return [('id', 'in', self._staff_projects().ids)]
    has_my_grant = fields.Boolean(compute='_compute_my_grant', search='_search_my_grant')

    @api.depends_context('uid', 'allowed_company_ids')
    def _compute_my_grant(self):
        mine = self.env['fieldhub.membership']._current().project_id
        for project in self:
            project.has_my_grant = project in mine

    def _search_my_grant(self, operator, value):
        if operator != 'in':
            return NotImplemented
        return [('id', 'in', self.env['fieldhub.membership']._current().project_id.ids)]

    @api.constrains('native_id', 'workspace_id')
    def _company(self):
        for rec in self:
            rec.native_id.check_access('write')
            if rec.native_id.company_id != rec.workspace_id.company_id or rec.native_id.privacy_visibility != 'followers':
                raise ValidationError('Select a private project owned by this company.')


class Package(models.Model):
    _name = 'fieldhub.work.package'
    _inherit = 'fieldhub.scoped'
    _description = 'Work package'
    name = fields.Char(required=True)
    project_id = fields.Many2one('fieldhub.secure.project', required=True, ondelete='restrict')
    workspace_id = fields.Many2one(related='project_id.workspace_id', store=True)
    brief = fields.Text(string='Shared instructions')
    threshold = fields.Integer(default=3, required=True, string='Lowest approval authority (1–9)')
    _limit = models.Constraint('CHECK(threshold BETWEEN 1 AND 9)', 'Choose level 1–9.')
    has_my_grant = fields.Boolean(compute='_compute_my_grant', search='_search_my_grant')

    @api.depends_context('uid', 'allowed_company_ids')
    def _compute_my_grant(self):
        mine = self.env['fieldhub.membership']._current().package_ids
        for package in self:
            package.has_my_grant = package in mine

    def _search_my_grant(self, operator, value):
        if operator != 'in':
            return NotImplemented
        return [('id', 'in', self.env['fieldhub.membership']._current().package_ids.ids)]


class Scope(models.AbstractModel):
    _name = 'fieldhub.scope'
    _inherit = 'fieldhub.scoped'
    _description = 'Project assignment'
    project_id = fields.Many2one('fieldhub.secure.project', required=True, ondelete='restrict')
    workspace_id = fields.Many2one(related='project_id.workspace_id', store=True)
    role = fields.Selection(ROLES, required=True)
    authority_level = fields.Integer(default=9, required=True)
    delegated = fields.Boolean(string='Allow package approval')
    access_until = fields.Datetime()

    @api.constrains('package_ids', 'project_id', 'authority_level', 'role')
    def _validate_scope(self):
        for rec in self.sudo():
            if not 1 <= rec.authority_level <= 9 or any(p.project_id != rec.project_id for p in rec.package_ids):
                raise ValidationError('Invalid level or package outside project.')
            if rec.role in ('supplier', 'subcontractor') and not rec.package_ids:
                raise ValidationError('Assign a work package.')


class Membership(models.Model):
    _name = 'fieldhub.membership'
    _inherit = 'fieldhub.scope'
    _description = 'Project access'
    _rec_name = 'user_id'
    user_id = fields.Many2one('res.users', required=True, ondelete='restrict')
    package_ids = fields.Many2many('fieldhub.work.package')
    active = fields.Boolean(default=True)
    _unique = models.Constraint('UNIQUE(project_id, user_id)', 'Reactivate or update the existing grant.')

    def _current(self):
        uid = self.env.uid
        now = fields.Datetime.now()
        grants = self.sudo().search([('user_id', '=', uid), ('active', '=', True),
            ('workspace_id.enabled', '=', True), ('project_id.native_id.active', '=', True),
            '|', ('access_until', '=', False), ('access_until', '>', now),
            '|', ('workspace_id.valid_until', '=', False), ('workspace_id.valid_until', '>', now)])
        return grants.filtered(lambda g: g.project_id.native_id.company_id == g.workspace_id.company_id
            and g.project_id.native_id.privacy_visibility == 'followers'
            and (g.user_id.share if g.role not in ('manager', 'employee') else
                 g.workspace_id.company_id in g.user_id.company_ids))

    def _authorize(self, package, action):
        self.ensure_one()
        return permitted(self.role, self.authority_level, action, package.threshold,
                         self.delegated, package in self.package_ids and package.project_id == self.project_id)


class Invitation(models.Model):
    _name = 'fieldhub.invitation'
    _inherit = 'fieldhub.scope'
    _description = 'Workspace invitation'
    _rec_name = 'email'
    email = fields.Char(required=True)
    package_ids = fields.Many2many('fieldhub.work.package')
    token_digest = fields.Char(copy=False, groups='base.group_system')
    expires_at = fields.Datetime(readonly=True, copy=False)
    consumed = fields.Boolean(readonly=True, copy=False)
    recipient_id = fields.Many2one('res.users', readonly=True, copy=False, ondelete='restrict')

    @api.model_create_multi
    def create(self, vals_list):
        # Clear caller-supplied values and context defaults.
        return super().create([dict(vals, consumed=False, expires_at=False, recipient_id=False)
                               for vals in vals_list])

    def write(self, vals):
        if not self.env.su:
            raise AccessError('Cancel and replace an invitation to change its terms.')
        return super().write(vals)

    def action_send(self):
        self.ensure_one()
        self.check_access('write')
        self._check_workspace()
        self.env.cr.execute('SELECT id FROM fieldhub_invitation WHERE id=%s FOR UPDATE', [self.id])
        self.invalidate_recordset()
        if self.consumed:
            raise ValidationError('Invitation closed.')
        email = email_normalize(self.email)
        if not email or email.casefold() != self.email.strip().casefold():
            raise ValidationError('Enter one work email.')
        company = self.sudo().workspace_id.company_id
        users = self.env['res.users'].sudo().with_context({}, no_reset_password=True,
            allowed_company_ids=[company.id], active_test=False)
        user = users.search([('login', '=', email)], limit=1)
        if not user:
            user = users.create(dict(name=email, login=email, email=email, company_id=company.id,
                company_ids=[Command.set([company.id])],
                group_ids=[Command.set([self.env.ref('base.group_portal').id])]))
            user.with_context(create_user=True)._action_reset_password(signup_type='signup')
        if (not user.active or email_normalize(user.email) != email or user._is_public()
                or (self.role not in ('employee', 'manager') and not user.share)
                or (self.role in ('employee', 'manager') and company not in user.company_ids)):
            raise ValidationError('Account incompatible with this assignment.')
        code = secrets.token_urlsafe(32)
        self.sudo().write(dict(token_digest=hashlib.sha256(code.encode()).hexdigest(),
            recipient_id=user.id, expires_at=fields.Datetime.now() + timedelta(hours=24)))
        self.env['mail.mail'].sudo().with_context({}).create(dict(
            subject='FieldHub project invitation', email_to=email, auto_delete=True,
            body_html=Markup('<p>Sign in to <a href="%s/fieldhub">FieldHub</a> and enter this single-use code within 24 hours.</p><code>%s</code>') % (self.get_base_url(), code)))

    def action_cancel(self):
        self.check_access('write')
        self.sudo().write(dict(consumed=True, token_digest=False))

    @api.model
    def _redeem(self, code):
        user = self.env.user
        digest = hashlib.sha256(code.encode()).hexdigest()
        self.env.cr.execute('SELECT id FROM fieldhub_invitation WHERE token_digest=%s FOR UPDATE', [digest])
        row = self.env.cr.fetchone()
        if not row:
            raise AccessError('Invalid code.')
        rec = self.sudo().browse(row[0])
        rec.invalidate_recordset()
        now = fields.Datetime.now()
        if (not user.active or user._is_public()
                or (rec.role in ('employee', 'manager') and rec.workspace_id.company_id not in user.sudo().company_ids)
                or (rec.role not in ('employee', 'manager') and not user.share)
                or rec.consumed or rec.recipient_id.id != user.id or rec.token_digest != digest
                or email_normalize(user.email) != email_normalize(rec.email)
                or not rec.expires_at or rec.expires_at <= now or (rec.access_until and rec.access_until <= now)):
            raise AccessError('Invalid code.')
        rec._check_workspace()
        grants = self.env['fieldhub.membership'].sudo().with_context({}, active_test=False)
        if grants.search_count([('project_id', '=', rec.project_id.id), ('user_id', '=', user.id)]):
            raise AccessError('Existing assignment.')
        grants.create(dict(project_id=rec.project_id.id, user_id=user.id, role=rec.role,
            authority_level=rec.authority_level, delegated=rec.delegated, access_until=rec.access_until,
            package_ids=[Command.set(rec.package_ids.ids)]))
        rec.action_cancel()


class NativeProject(models.Model):
    _inherit = 'project.project'
    fieldhub_links = fields.One2many('fieldhub.secure.project', 'native_id', readonly=True,
                                    groups='fieldhub_access.group_master')

    def write(self, vals):
        if {'company_id', 'privacy_visibility'} & vals.keys():
            for record in self.sudo():
                if record.fieldhub_links and (vals.get('company_id', record.company_id.id) != record.company_id.id
                        or vals.get('privacy_visibility', 'followers') != 'followers'):
                    raise AccessError('Linked workspace projects must stay private.')
        return super().write(vals)


class Submission(models.Model):
    _name = 'fieldhub.submission'
    _description = 'Package progress submission'
    _rec_name = 'package_id'
    package_id = fields.Many2one('fieldhub.work.package', required=True, ondelete='restrict')
    author_id = fields.Many2one('res.users', required=True, ondelete='restrict')
    note = fields.Text(required=True)
    approved_by = fields.Many2one('res.users', ondelete='restrict')
    approved_at = fields.Datetime()

    @api.model
    def _perform(self, package_id, action, note='', item=0):
        grants = self.env['fieldhub.membership']._current()
        package = grants.package_ids.filtered(lambda p: p.id == package_id)
        if not package or not any(g._authorize(package, action) for g in grants):
            raise AccessError('Access denied.')
        if action == 'submit' and 0 < len(note.strip()) <= 4000:
            return self.sudo().create(dict(package_id=package.id, note=note.strip(), author_id=self.env.uid))
        if action == 'approve':
            self.env.cr.execute('SELECT id FROM fieldhub_submission WHERE id=%s AND package_id=%s AND author_id<>%s AND approved_by IS NULL FOR UPDATE', [item, package_id, self.env.uid])
            if self.env.cr.fetchone():
                return self.sudo().browse(item).write(dict(approved_by=self.env.uid, approved_at=fields.Datetime.now()))
        raise AccessError('Request unavailable.')
