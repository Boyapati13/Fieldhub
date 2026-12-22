from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from .capture import TRADES

FLOW = [('shop_status', 'in_progress'), ('shop_status', 'complete'), ('ship_status', 'shipped'),
        ('ship_status', 'delivered'), ('install_status', 'installed')]
SYSTEM = {'shop_status', 'ship_status', 'install_status', 'manufacturing_order_id', 'install_task_id',
          'analytic_line_id'}


class Prefab(models.Model):
    _name = 'mep.prefab.assembly'
    _description = 'Prefab assembly'
    name = fields.Char(required=True)
    trade = fields.Selection(TRADES, required=True, default='mechanical')
    project_id = fields.Many2one('project.project', required=True)
    company_id = fields.Many2one(related='project_id.company_id', store=True)
    install_zone = fields.Char()
    product_id = fields.Many2one('product.product', required=True)
    assembly_cost = fields.Float()
    barcode = fields.Char(required=True, copy=False)
    manufacturing_order_id = fields.Many2one('mrp.production', readonly=True, copy=False)
    install_task_id = fields.Many2one('project.task', readonly=True, copy=False)
    analytic_line_id = fields.Many2one('account.analytic.line', readonly=True, copy=False)
    shop_status = fields.Selection([('queued', 'Queued'), ('in_progress', 'In progress'), ('complete', 'Complete')],
                                   default='queued', readonly=True, copy=False)
    ship_status = fields.Selection([('staged', 'Staged'), ('shipped', 'Shipped'), ('delivered', 'Delivered')],
                                   default='staged', readonly=True, copy=False)
    install_status = fields.Selection([('pending', 'Pending'), ('installed', 'Installed'),
                                       ('signed_off', 'Signed off')], default='pending', readonly=True, copy=False)
    _barcode = models.Constraint('UNIQUE(barcode)', 'Barcode already used.')

    @api.model_create_multi
    def create(self, vals_list):
        if any(SYSTEM & v.keys() for v in vals_list):
            raise AccessError(self.env._('Status is set by scanning.'))
        records = super().create(vals_list)
        records.check_access('create')
        for r in records:
            company = r.company_id or self.env.company
            super(Prefab, r).write({
                'manufacturing_order_id': self.env['mrp.production'].sudo().with_company(company).create(
                    {'product_id': r.product_id.id, 'product_qty': 1, 'company_id': company.id}).id,
                'install_task_id': self.env['project.task'].sudo().create(
                    {'name': self.env._('Install %s', r.name), 'project_id': r.project_id.id}).id})
        return records

    def write(self, vals):
        if SYSTEM & vals.keys():
            raise AccessError(self.env._('Status is set by scanning.'))
        return super().write(vals)

    @api.model
    def scan(self, barcode, expected):
        """Advance one step. expected is the step the scanner saw, so retries are safe."""
        rec = self.search([('barcode', '=', barcode)])
        if not rec:
            raise UserError(self.env._('Unknown barcode.'))
        rec.check_access('write')
        self.env.cr.execute('SELECT id FROM mep_prefab_assembly WHERE id=%s FOR UPDATE', [rec.id])
        rec.invalidate_recordset()
        field, value = FLOW[expected]
        done = next((i for i, (f, v) in enumerate(FLOW) if rec[f] != v and not rec._past(i)), len(FLOW))
        if expected < done:
            return done
        if expected > done:
            raise UserError(self.env._('Scan the earlier step first.'))
        vals = {field: value}
        if value == 'installed':
            s = rec.sudo()
            if not s.project_id.account_id:
                s.project_id._create_analytic_account()
            vals['analytic_line_id'] = self.env['account.analytic.line'].sudo().create({
                'name': s.name, 'account_id': s.project_id.account_id.id,
                'amount': -(s.assembly_cost or s.product_id.standard_price),
                'company_id': s.company_id.id or self.env.company.id}).id
            s.install_task_id.state = '1_done'
        super(Prefab, rec).write(vals)
        return done + 1

    def _past(self, step):
        field, value = FLOW[step]
        order = [k for k, _ in self._fields[field].selection]
        return order.index(self[field]) >= order.index(value)

    def action_next(self):
        self.ensure_one()
        step = next((i for i in range(len(FLOW)) if not self._past(i)), None)
        if step is not None:
            self.scan(self.barcode, step)

    def action_sign_off(self):
        self.check_access('write')
        if not self.env.user.has_group('fieldhub_mep_field_finance.group_mep_field_approver') \
                or any(r.install_status != 'installed' for r in self):
            raise UserError(self.env._('An approver signs off installed assemblies.'))
        super().write({'install_status': 'signed_off'})
