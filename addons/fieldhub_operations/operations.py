from odoo import api, fields, models
from odoo.exceptions import ValidationError


def related_action(record, title, model, domain, **defaults):
    record.ensure_one()
    record.check_access('read')
    record.env[model].check_access('read')
    return dict(type='ir.actions.act_window', name=title, res_model=model,
                view_mode='list,form', domain=domain,
                context={'default_' + key: value for key, value in defaults.items()})


class SystemPartner(models.Model):
    _inherit = 'res.partner'

    @api.model
    def _fh_brand_assistant(self):
        inbox = self.env.ref('mail.group_mail_notification_type_inbox').with_context(lang='en_US')
        if inbox.name == 'Receive notifications in Odoo':
            inbox.name = 'Receive notifications in FieldHub'
        partner = self.env.ref('base.partner_root')
        if partner.name == 'OdooBot':
            partner.with_context(tracking_disable=True).name = 'FieldHub Assistant'


class Opportunity(models.Model):
    _inherit = 'crm.lead'

    def action_fh_setup(self):
        self.ensure_one()
        self.check_access('read')
        project = self.env['project.project'].search([('fh_lead_id', '=', self.id)], limit=1)
        if project:
            return dict(type='ir.actions.act_window', res_model='project.project',
                        res_id=project.id, view_mode='form')
        action = self.env['ir.actions.actions']._for_xml_id('fieldhub_mep_field_finance.action_setup')
        action['context'] = dict(default_name=self.name, default_partner_id=self.partner_id.id,
                                 default_fh_lead_id=self.id)
        return action


class Setup(models.TransientModel):
    _inherit = 'mep.project.setup'

    fh_lead_id = fields.Many2one('crm.lead', string='Source opportunity')

    def action_create(self):
        self.ensure_one()
        lead = self.fh_lead_id
        if lead:
            lead.check_access('read')
            if (lead.company_id and lead.company_id != self.workspace_id.company_id
                    or lead.partner_id and lead.partner_id != self.partner_id):
                raise ValidationError(self.env._('Check the opportunity company and customer.'))
        result = super().action_create()
        if lead:
            self.env['project.project'].sudo().browse(result['res_id']).fh_lead_id = lead
        return result


class Project(models.Model):
    _inherit = 'project.project'

    fh_lead_id = fields.Many2one('crm.lead', string='Source opportunity', copy=False,
                                 groups='sales_team.group_sale_salesman', readonly=True)
    _one_project = models.Constraint('UNIQUE(fh_lead_id)', 'This opportunity already has a FieldHub project.')

    def action_fh_fabrication(self):
        self.ensure_one()
        self.check_access('read')
        assemblies = self.env['mep.prefab.assembly']
        orders = self.env['mrp.production']
        if assemblies.has_access('read'):
            orders |= assemblies.search([('project_id', '=', self.id)]).manufacturing_order_id
        if self.env['stock.move'].has_access('read'):
            moves = self.env['stock.move'].search([
                ('picking_id.project_id', '=', self.id), ('is_subcontract', '=', True)])
            orders |= moves._get_subcontract_production()
        return related_action(self, self.env._('Prefab and subcontract orders'), 'mrp.production',
                              [('id', 'in', orders.ids)])

    def action_fh_jobs(self):
        return related_action(self, self.env._('Recruitment'), 'hr.job',
                              [('fh_project_id', '=', self.id)], fh_project_id=self.id,
                              company_id=self.company_id.id or self.env.company.id)

    def action_fh_repairs(self):
        return related_action(self, self.env._('Service repairs'), 'repair.order',
                              [('fh_service_id.project_id', '=', self.id)])

    def action_fh_batches(self):
        return related_action(self, self.env._('Site transport'), 'stock.picking.batch',
                              [('picking_ids.project_id', '=', self.id)])

    def action_fh_lots(self):
        moves = self.env['stock.move.line'].search([
            ('picking_id.project_id', '=', self.id), ('state', '=', 'done'), ('lot_id', '!=', False)])
        return related_action(self, self.env._('Project lots and serials'), 'stock.lot',
                              [('id', 'in', moves.lot_id.ids)])

    def action_fh_costs(self):
        return related_action(self, self.env._('Landed costs'), 'stock.landed.cost',
                              [('picking_ids.project_id', '=', self.id)])

    def action_fh_agreements(self):
        orders = self.env['purchase.order'].search([('project_id', '=', self.id)])
        return related_action(self, self.env._('Agreements used'), 'purchase.requisition',
                              [('id', 'in', orders.requisition_id.ids)])

    def action_fh_files(self):
        self.ensure_one()
        self.check_access('read')
        domains = [[('res_model', '=', 'project.project'), ('res_id', '=', self.id)]]
        for model in ('project.task', 'mep.material.request', 'mep.site.capture',
                      'mep.prefab.assembly', 'stock.picking', 'purchase.order'):
            if self.env[model].has_access('read'):
                ids = self.env[model].search([('project_id', '=', self.id)]).ids
                domains.append([('res_model', '=', model), ('res_id', 'in', ids)])
        drawings = self.env['fieldhub.drawing']
        if drawings.has_access('read'):
            ids = drawings.search([('project_id.native_id', '=', self.id)]).ids
            domains.append([('res_model', '=', drawings._name), ('res_id', 'in', ids),
                            ('res_field', '=', 'attachment')])
        from odoo.fields import Domain
        return related_action(self, self.env._('Project files'), 'ir.attachment',
                              list(Domain.OR(domains)), res_model='project.project', res_id=self.id)


class Job(models.Model):
    _inherit = 'hr.job'

    fh_project_id = fields.Many2one('project.project', string='Hiring project', copy=False,
                                    check_company=True, groups='hr_recruitment.group_hr_recruitment_user')


class Service(models.Model):
    _inherit = 'project.task'

    def action_fh_repairs(self):
        self.ensure_one()
        if not self.fh_service:
            raise ValidationError(self.env._('Select a service job.'))
        return related_action(self, self.env._('Repairs'), 'repair.order',
                              [('fh_service_id', '=', self.id)], fh_service_id=self.id,
                              partner_id=self.partner_id.id or self.project_id.partner_id.id,
                              company_id=self.company_id.id or self.env.company.id)


class Repair(models.Model):
    _inherit = 'repair.order'

    fh_service_id = fields.Many2one('project.task', string='Service job', check_company=True,
                                    domain=[('fh_service', '=', True)], index=True, copy=False)

    @api.constrains('fh_service_id', 'company_id')
    def _check_service(self):
        for repair in self.filtered('fh_service_id'):
            task = repair.fh_service_id
            task.check_access('read')
            if not task.fh_service or task.company_id and task.company_id != repair.company_id:
                raise ValidationError(self.env._('Choose a service job in the repair company.'))


class Certificate(models.Model):
    _inherit = 'fieldhub.certificate'

    fh_training_id = fields.Many2one('hr.resume.line', string='Training certificate', copy=False,
                                     groups='hr.group_hr_user', ondelete='restrict')
    _unique_evidence = models.Constraint('UNIQUE(workspace_id, fh_training_id, name)',
                                        'This qualification is already recorded for this workspace.')

    @api.onchange('fh_training_id')
    def _training_expiry(self):
        if self.fh_training_id.date_end:
            self.expiry = self.fh_training_id.date_end

    @api.constrains('user_id', 'workspace_id', 'fh_training_id', 'expiry')
    def _check_training(self):
        for cert in self:
            line = cert.sudo().fh_training_id
            if line and (line.employee_id.user_id != cert.user_id
                         or line.employee_id.company_id != cert.workspace_id.company_id
                         or not line.survey_id.certification
                         or line.date_end and cert.expiry > line.date_end):
                raise ValidationError(self.env._('Check certification, worker, workspace and expiry.'))
