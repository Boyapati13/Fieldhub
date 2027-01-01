from odoo import api, fields, models, Command
from odoo.exceptions import AccessError, UserError
from odoo.tools import email_normalize

# The only roles this form can hand out: no administrator or finance rights.
ROLES = {'site': ('Site worker', ['fieldhub_access.group_field_user',
                                  'fieldhub_mep_field_finance.group_mep_field_user']),
         'supervisor': ('Site supervisor', ['fieldhub_mep_field_finance.group_mep_field_approver']),
         'store': ('Storekeeper', ['stock.group_stock_user'])}


class Staff(models.TransientModel):
    _name = 'mep.staff.add'
    _description = 'Add an employee account'
    name = fields.Char(required=True)
    email = fields.Char(required=True)
    role = fields.Selection([(k, v[0]) for k, v in ROLES.items()], required=True, default='site')
    workspace_id = fields.Many2one('fieldhub.workspace', required=True)
    project_ids = fields.Many2many('fieldhub.secure.project', string='Projects',
                                   domain="[('workspace_id', '=', workspace_id)]")
    setup_link = fields.Char('Password setup link', readonly=True)

    def action_create(self):
        self.ensure_one()
        user, workspace = self.env.user, self.workspace_id.sudo()
        if not (user.has_group('fieldhub_access.group_master') or (
                user.has_group('fieldhub_access.group_company_admin') and user in workspace.admin_ids
                and workspace.company_id in self.env.companies)):
            raise AccessError(self.env._('Only an administrator of this company can add employees.'))
        if not workspace.enabled:
            raise UserError(self.env._('This company workspace is not enabled.'))
        login = email_normalize(self.email)
        if not login:
            raise UserError(self.env._('Enter a valid email address.'))
        if self.env['res.users'].sudo().with_context(active_test=False).search_count(
                ['|', ('login', '=ilike', login), ('email', '=ilike', login)]):
            # Never change an existing account from here: it may belong to another company.
            raise UserError(self.env._('An account with this email already exists.'))
        if self.project_ids.sudo().workspace_id - workspace:
            raise AccessError(self.env._('Choose projects of this company only.'))
        company = workspace.company_id
        groups = [self.env.ref(x).id for x in ['base.group_user'] + ROLES[self.role][1]]
        account = self.env['res.users'].sudo().with_context(no_reset_password=True).create({
            'name': self.name, 'login': login, 'email': login, 'company_id': company.id,
            'company_ids': [Command.set(company.ids)], 'group_ids': [Command.set(groups)]})
        self.env['hr.employee'].sudo().create(
            {'name': self.name, 'user_id': account.id, 'company_id': company.id, 'work_email': login})
        for project in self.project_ids.sudo():
            packages = self.env['fieldhub.work.package'].sudo().search([('project_id', '=', project.id)])
            self.env['fieldhub.membership'].sudo().create({
                'project_id': project.id, 'user_id': account.id, 'role': 'employee',
                'package_ids': [Command.set(packages.ids)]})
        account.partner_id.signup_prepare()
        self.setup_link = account.partner_id._get_signup_url()
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': self.id, 'view_mode': 'form',
                'views': [(False, 'form')], 'target': 'new'}
