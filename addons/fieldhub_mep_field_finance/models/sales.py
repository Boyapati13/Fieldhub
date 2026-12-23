from odoo import fields, models, Command
from odoo.exceptions import UserError


class SaleOrder(models.Model):
    _inherit = 'sale.order'
    mep_boq_count = fields.Integer(compute='_mep_boq_count', compute_sudo=True)

    def _mep_boq_count(self):
        for order in self:
            order.mep_boq_count = self.env['mep.boq.line'].search_count([('sale_line_id', 'in', order.order_line.ids)])

    def action_mep_create_boq(self):
        """Create the BOQ from the confirmed order, or refresh lines not yet claimed."""
        self.ensure_one()
        self.check_access('write')
        if self.state != 'sale' or not self.project_id:
            raise UserError(self.env._('Confirm the order and choose its project first.'))
        Boq = self.env['mep.boq.line'].sudo()
        kept = []
        for number, line in enumerate(self.order_line.filtered(
                lambda l: not l.display_type and l.product_uom_qty > 0), 1):
            values = {'contract_qty': line.product_uom_qty,
                      'unit_rate': line.price_subtotal / line.product_uom_qty}
            boq = Boq.search([('sale_line_id', '=', line.id)], limit=1)
            if not boq:
                Boq.create(dict(values, project_id=self.project_id.id, sale_line_id=line.id,
                                code='%s-%02d' % (self.name, number), description=line.name,
                                uom=line.product_uom_id.id))
            elif not boq.certified_percent:
                boq.write(values)
            elif any(abs(boq[name] - value) > 0.005 for name, value in values.items()):
                kept.append(boq.code)
        if kept:
            self.message_post(body=self.env._('Already claimed, so not changed: %s. Raise a variation.',
                                              ', '.join(kept)))
        return True

    def _create_invoices(self, *args, **kwargs):
        if any(order.mep_boq_count for order in self):
            raise UserError(self.env._('This order is billed from progress claims, not from the order.'))
        return super()._create_invoices(*args, **kwargs)


class Boq(models.Model):
    _inherit = 'mep.boq.line'
    sale_line_id = fields.Many2one('sale.order.line', readonly=True, copy=False, ondelete='restrict', index=True)
    _sale_line = models.Constraint('UNIQUE(sale_line_id)', 'This sales line already has a BOQ line.')


class RaBill(models.Model):
    _inherit = 'mep.ra.bill'

    def _invoiceable(self, boq):
        """A contract line can only be claimed from the customer who ordered it."""
        order = boq.sudo().sale_line_id.order_id
        return not order or self.partner_id in (order.partner_id | order.partner_invoice_id)

    def _work_rows(self):
        rows, other = [], 0
        for claim in self.sudo().boq_lines:
            line = claim.boq_line_id.sale_line_id
            if not line:
                other += claim.gross - claim.prior
                continue
            quantity = (claim.percent - claim.prior_percent) / 100 * claim.boq_line_id.contract_qty
            rows.append({'name': claim.boq_line_id.description, 'quantity': quantity,
                         'product_id': line.product_id.id, 'price_unit': line.price_unit,
                         'discount': line.discount, 'tax_ids': [Command.set(line.tax_ids.ids)],
                         'sale_line_ids': [Command.link(line.id)]})
        return rows, other
