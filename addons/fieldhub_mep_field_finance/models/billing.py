from odoo import api, fields, models, Command
from odoo.exceptions import AccessError, UserError, ValidationError


def need(env, group):
    if not env.su and not env.user.has_group('fieldhub_mep_field_finance.' + group):
        raise AccessError(env._('You do not have the role for this step.'))


class Company(models.Model):
    _inherit = 'res.company'
    mep_retention_account_id = fields.Many2one('account.account', string='Retention account', domain=[('account_type', '=', 'asset_current')],
                                               help='A current asset account. Odoo does not allow receivable accounts on invoice lines.')


class Boq(models.Model):
    _name = 'mep.boq.line'
    _description = 'BOQ line'
    _rec_name = 'code'
    project_id = fields.Many2one('project.project', required=True)
    company_id = fields.Many2one(related='project_id.company_id', store=True)
    phase_id = fields.Many2one('project.task')
    code = fields.Char(required=True)
    description = fields.Char(required=True)
    uom = fields.Many2one('uom.uom', string='Unit')
    contract_qty = fields.Float(required=True)
    unit_rate = fields.Float(required=True, groups='fieldhub_mep_field_finance.group_mep_field_approver,project.group_project_manager')
    contract_amount = fields.Float(compute='_amounts', store=True, groups='fieldhub_mep_field_finance.group_mep_field_approver,project.group_project_manager')
    qty_installed = fields.Float(readonly=True, copy=False)
    percent_complete = fields.Float(compute='_amounts', store=True)
    certified_percent = fields.Float(readonly=True, copy=False)
    retention_percent = fields.Float(compute='_retention', store=True, readonly=False, precompute=True)
    state = fields.Selection([('open', 'Open'), ('complete', 'Complete')], compute='_amounts', store=True)

    @api.depends('project_id')
    def _retention(self):
        for l in self:
            l.retention_percent = l.project_id.mep_retention_percent

    @api.depends('contract_qty', 'unit_rate', 'qty_installed')
    def _amounts(self):
        for l in self:
            l.contract_amount = l.contract_qty * l.unit_rate
            l.percent_complete = 100 * l.qty_installed / l.contract_qty if l.contract_qty else 0
            l.state = 'complete' if l.percent_complete >= 100 else 'open'

    def _add_qty(self, qty):
        self.ensure_one()
        self.env.cr.execute('SELECT qty_installed, contract_qty FROM mep_boq_line WHERE id=%s FOR UPDATE', [self.id])
        self.invalidate_recordset()
        total = self.qty_installed + qty
        if total > self.contract_qty + 1e-6:
            raise ValidationError(self.env._('%s exceeds the contract quantity. Raise a variation.', self.code))
        self.qty_installed = max(total, 0)


class Ledger(models.Model):
    _name = 'mep.retention.ledger'
    _description = 'Retention ledger'
    _rec_name = 'project_id'
    project_id = fields.Many2one('project.project', required=True)
    company_id = fields.Many2one(related='project_id.company_id', store=True)
    partner_id = fields.Many2one('res.partner', required=True)
    contract_amount = fields.Float(compute='_contract', store=True)
    retention_percent = fields.Float(related='project_id.mep_retention_percent')
    retention_held_to_date = fields.Float(readonly=True)
    retention_released_to_date = fields.Float(readonly=True)
    retention_balance = fields.Float(compute='_balance', store=True)
    release_trigger = fields.Selection([('practical', 'Practical completion'), ('defects', 'Defects liability')],
                                       required=True, default='practical')
    release_date = fields.Date(readonly=True)
    release_invoice_id = fields.Many2one('account.move', readonly=True)
    _one = models.Constraint('UNIQUE(project_id, partner_id)', 'A ledger already exists.')

    @api.depends('project_id.mep_boq_ids.contract_amount')
    def _contract(self):
        for r in self:
            r.contract_amount = sum(r.sudo().project_id.mep_boq_ids.mapped('contract_amount'))

    @api.depends('retention_held_to_date', 'retention_released_to_date')
    def _balance(self):
        for r in self:
            r.retention_balance = r.retention_held_to_date - r.retention_released_to_date

    def action_release(self):
        self.ensure_one()
        need(self.env, 'group_mep_finance')
        self.check_access('read')
        self.env.cr.execute('SELECT id FROM mep_retention_ledger WHERE id=%s FOR UPDATE', [self.id])
        self.invalidate_recordset()
        if self.release_trigger == 'practical' and not self.sudo().project_id.stage_id.mep_practical_completion:
            raise UserError(self.env._('The project is not at practical completion.'))
        if self.retention_balance <= 0:
            raise UserError(self.env._('There is no retention to release.'))
        amount = self.retention_balance
        move = _invoice(self.env, self, [(self.env._('Retention release'), amount, True)])
        self.sudo().write({'retention_released_to_date': self.retention_released_to_date + amount,
                           'release_date': fields.Date.context_today(self), 'release_invoice_id': move.id})


def _invoice(env, record, rows, contract=()):
    """Draft customer invoice. rows: (label, amount, is_retention)."""
    company = record.company_id or env.company
    account = company.sudo().mep_retention_account_id
    if any(r[2] and r[1] for r in rows) and not account:
        raise UserError(env._('Set the retention account on the company.'))
    if account and account.account_type != 'asset_current':
        raise UserError(env._('The retention account must be a current asset account.'))
    analytic = record.project_id.sudo().account_id
    lines = [Command.create(dict({'name': name, 'quantity': 1, 'price_unit': amount, 'tax_ids': [Command.clear()]},
                                 **({'account_id': account.id} if held else {}),
                                 **({'analytic_distribution': {str(analytic.id): 100}} if analytic and not held and amount > 0 else {})))
             for name, amount, held in rows if amount]
    for values in contract:
        share = {'analytic_distribution': {str(analytic.id): 100}} if analytic else {}
        lines.insert(0, Command.create(dict(values, **share)))
    return env['account.move'].sudo().with_company(company).create({
        'move_type': 'out_invoice', 'partner_id': record.partner_id.id, 'company_id': company.id,
        'invoice_line_ids': lines})


class RaBill(models.Model):
    _name = 'mep.ra.bill'
    _description = 'Progress claim'
    _rec_name = 'project_id'
    project_id = fields.Many2one('project.project', required=True)
    company_id = fields.Many2one(related='project_id.company_id', store=True)
    partner_id = fields.Many2one('res.partner', required=True)
    boq_lines = fields.One2many('mep.ra.line', 'bill_id', readonly=True)
    gross_amount = fields.Float('Gross to date', compute='_totals', store=True)
    prior_certified = fields.Float(compute='_totals', store=True)
    this_certificate = fields.Float(compute='_totals', store=True)
    retention_deduction = fields.Float(compute='_totals', store=True)
    advance_recovery = fields.Float()
    net_payable = fields.Float(compute='_totals', store=True)
    state = fields.Selection([(s, s.title()) for s in ('draft', 'submitted', 'certified', 'invoiced')],
                             default='draft', readonly=True, copy=False)
    invoice_id = fields.Many2one('account.move', readonly=True, copy=False)

    @api.depends('boq_lines.gross', 'boq_lines.prior', 'boq_lines.retention', 'advance_recovery')
    def _totals(self):
        for b in self:
            b.gross_amount = sum(b.boq_lines.mapped('gross'))
            b.prior_certified = sum(b.boq_lines.mapped('prior'))
            b.this_certificate = b.gross_amount - b.prior_certified
            b.retention_deduction = sum(b.boq_lines.mapped('retention'))
            b.net_payable = b.this_certificate - b.retention_deduction - b.advance_recovery

    @api.model_create_multi
    def create(self, vals_list):
        if any({'state', 'invoice_id', 'boq_lines'} & v.keys() for v in vals_list):
            raise AccessError(self.env._('Use the claim buttons.'))
        return super().create(vals_list)

    def write(self, vals):
        if {'state', 'invoice_id', 'boq_lines'} & vals.keys() or any(b.state != 'draft' for b in self):
            raise AccessError(self.env._('Issued claims are locked.'))
        return super().write(vals)

    def _step(self, source):
        self.ensure_one()
        self.check_access('write')
        self.env.cr.execute('SELECT id FROM mep_ra_bill WHERE id=%s FOR UPDATE', [self.id])
        self.invalidate_recordset()
        if self.state != source:
            raise UserError(self.env._('This step is not available.'))

    def action_pull(self):
        self._step('draft')
        self.sudo().boq_lines.unlink()
        lines = self.env['mep.boq.line'].search([('project_id', '=', self.project_id.id)])
        self.env['mep.ra.line'].sudo().create([{
            'bill_id': self.id, 'boq_line_id': l.id, 'percent': l.percent_complete,
            'prior_percent': l.certified_percent, 'amount': l.contract_amount,
            'retention_percent': l.retention_percent,
        } for l in lines if l.percent_complete > l.certified_percent and self._invoiceable(l)])

    def action_submit(self):
        self._step('draft')
        if not self.boq_lines or self.advance_recovery < 0 or self.net_payable < 0:
            raise ValidationError(self.env._('Pull progress and check the advance recovery.'))
        super().write({'state': 'submitted'})

    def action_certify(self):
        need(self.env, 'group_mep_field_approver')
        self._step('submitted')
        for l in self.sudo().boq_lines:
            if abs(l.boq_line_id.certified_percent - l.prior_percent) > 1e-6 \
                    or l.percent > l.boq_line_id.percent_complete + 1e-6:
                raise UserError(self.env._('Progress changed since this claim was pulled. Raise a new claim.'))
            l.boq_line_id.certified_percent = l.percent
        Ledger_ = self.env['mep.retention.ledger'].sudo()
        ledger = Ledger_.search([('project_id', '=', self.project_id.id), ('partner_id', '=', self.partner_id.id)]) \
            or Ledger_.create({'project_id': self.project_id.id, 'partner_id': self.partner_id.id})
        ledger.retention_held_to_date += self.retention_deduction
        super().write({'state': 'certified'})

    def action_invoice(self):
        need(self.env, 'group_mep_finance')
        self._step('certified')
        contract, other = self._work_rows()
        move = _invoice(self.env, self, [
            (self.env._('Work certified this period'), round(other, 2), False),
            (self.env._('Less retention'), -self.retention_deduction, True),
            (self.env._('Less advance recovery'), -self.advance_recovery, False)], contract)
        super().write({'state': 'invoiced', 'invoice_id': move.id})


class RaLine(models.Model):
    _name = 'mep.ra.line'
    _description = 'Claim line'
    bill_id = fields.Many2one('mep.ra.bill', required=True, ondelete='cascade')
    boq_line_id = fields.Many2one('mep.boq.line', required=True, ondelete='restrict')
    percent = fields.Float('% to date')
    prior_percent = fields.Float('% certified before')
    amount = fields.Float('Contract amount')
    retention_percent = fields.Float()
    gross = fields.Float(compute='_values', store=True)
    prior = fields.Float(compute='_values', store=True)
    retention = fields.Float(compute='_values', store=True)

    @api.depends('percent', 'prior_percent', 'amount', 'retention_percent')
    def _values(self):
        for l in self:
            l.gross = round(l.amount * l.percent / 100, 2)
            l.prior = round(l.amount * l.prior_percent / 100, 2)
            l.retention = round((l.gross - l.prior) * l.retention_percent / 100, 2)
