from datetime import timedelta

from odoo import api, fields, models, Command
from odoo.exceptions import AccessError, UserError


class Project(models.Model):
    _inherit = 'project.project'
    mep_client_portal = fields.Boolean('Share with client online', copy=False)
    mep_progress = fields.Float('Value installed %', compute='_mep_progress', compute_sudo=True)

    @api.depends('mep_boq_ids.contract_amount', 'mep_boq_ids.qty_installed')
    def _mep_progress(self):
        for project in self:
            lines = project.mep_boq_ids
            total = sum(lines.mapped('contract_amount'))
            project.mep_progress = 100 * sum(l.qty_installed * l.unit_rate for l in lines) / total if total else 0


class Capture(models.Model):
    _inherit = 'mep.site.capture'
    # Separate from the internal note, so nothing internal is published by accident.
    client_note = fields.Text('Update for the client', copy=False)
    client_shared = fields.Boolean(readonly=True, copy=False)

    def write(self, vals):
        if 'client_shared' in vals:
            raise AccessError(self.env._('Use Share with client.'))
        if vals and set(vals) == {'client_note'} and not any(r.client_shared for r in self):
            # Office staff word the update after the capture is posted.
            self._mep_need_approver()
            return models.Model.write(self, vals)
        return super().write(vals)

    def _mep_need_approver(self):
        self.check_access('read')
        if not self.env.user.has_group('fieldhub_mep_field_finance.group_mep_field_approver'):
            raise AccessError(self.env._('Only approvers publish updates to clients.'))

    def action_share_client(self):
        self._mep_need_approver()
        for capture in self.sudo():
            if capture.state != 'posted' or not (capture.client_note or '').strip():
                raise UserError(self.env._('Post the capture and write the client update first.'))
            models.Model.write(capture, {'client_shared': True})

    def action_unshare_client(self):
        self._mep_need_approver()
        models.Model.write(self.sudo(), {'client_shared': False})

    def action_reject(self):
        result = super().action_reject()
        models.Model.write(self.sudo(), {'client_shared': False})
        return result


class SaleOrder(models.Model):
    _inherit = 'sale.order'
    mep_variation_id = fields.Many2one('fieldhub.site.record', string='Variation', readonly=True, copy=False)

    def action_confirm(self):
        result = super().action_confirm()
        for order in self.sudo().filtered('mep_variation_id'):
            # The client's signature confirms the order: the extra goes into the BOQ.
            order.action_mep_create_boq()
            boq = self.env['mep.boq.line'].sudo().search([('sale_line_id', 'in', order.order_line.ids)], limit=1)
            models.Model.write(order.mep_variation_id, {'mep_boq_line_id': boq.id})
        return result


class Variation(models.Model):
    _inherit = 'fieldhub.site.record'

    def _mep_open_quote(self):
        return self.env['sale.order'].sudo().search(
            [('mep_variation_id', '=', self.id), ('state', '!=', 'cancel')], limit=1)

    def action_add_to_contract(self):
        if self._mep_open_quote():
            raise UserError(self.env._('This variation is with the client for signature.'))
        return super().action_add_to_contract()

    def action_send_to_client(self):
        """Create a quotation the client signs in the portal."""
        self.ensure_one()
        self._need_admin()
        self.env.cr.execute('SELECT id FROM fieldhub_site_record WHERE id=%s FOR UPDATE', [self.id])
        record = self.sudo()
        record.invalidate_recordset()
        project = record.project_id.native_id
        if record.kind != 'variation' or record.outcome not in ('approved', 'comments') \
                or record.state not in ('answered', 'closed'):
            raise UserError(self.env._('Approve the variation internally first.'))
        if record.mep_boq_line_id or record._mep_open_quote():
            raise UserError(self.env._('This variation was already sent or added.'))
        if record.client_value <= 0 or not project.partner_id:
            raise UserError(self.env._('Enter the agreed price and set the project client.'))
        contract = self.env['sale.order'].sudo().search(
            [('project_id', '=', project.id), ('state', '=', 'sale'), ('mep_variation_id', '=', False)],
            limit=1, order='id')
        company = project.company_id or self.env.company
        order = self.env['sale.order'].sudo().with_company(company).create({
            'partner_id': project.partner_id.id, 'company_id': company.id, 'project_id': project.id,
            'mep_variation_id': record.id, 'require_signature': True,
            'client_order_ref': record.reference,
            'validity_date': fields.Date.context_today(self) + timedelta(days=30),
            'order_line': [Command.create({
                'product_id': self.env.ref('fieldhub_mep_field_finance.variation_product').id,
                'name': '%s %s\n%s' % (record.reference, record.name, record.description or ''),
                'product_uom_qty': 1, 'price_unit': record.client_value,
                'tax_ids': [Command.set(contract.order_line[:1].tax_ids.ids)]})]})
        return {'type': 'ir.actions.act_window', 'res_model': 'sale.order', 'res_id': order.id,
                'view_mode': 'form', 'views': [(False, 'form')]}


class Membership(models.Model):
    _inherit = 'fieldhub.membership'

    def _mep_sync_team(self, pairs=()):
        """Keep the project's site team in step with employee access grants."""
        pairs = set(pairs) | {(g.sudo().project_id.native_id.id, g.sudo().user_id.id) for g in self}
        for project_id, user_id in pairs:
            project = self.env['project.project'].sudo().browse(project_id)
            user = self.env['res.users'].sudo().browse(user_id)
            granted = self.env['fieldhub.membership'].sudo().search_count(
                [('project_id.native_id', '=', project_id), ('user_id', '=', user_id), ('active', '=', True),
                 ('role', 'in', ['employee', 'manager'])], limit=1)
            if granted and not user.share:
                project.mep_user_ids = [Command.link(user_id)]
                # Private projects are readable only by the users listed here.
                if user not in project.allowed_internal_user_ids:
                    project.allowed_internal_user_ids = [Command.link(user_id)]
                user.group_ids = [Command.link(self.env.ref(x).id) for x in (
                    'fieldhub_access.group_field_user', 'fieldhub_mep_field_finance.group_mep_field_user')]
            elif not granted:
                project.mep_user_ids = [Command.unlink(user_id)]
                if user in project.allowed_internal_user_ids:
                    project.allowed_internal_user_ids = [Command.unlink(user_id)]

    @api.model
    def _mep_sync_all(self):
        """Apply existing grants after an upgrade."""
        self.sudo().search([])._mep_sync_team()

    @api.model_create_multi
    def create(self, vals_list):
        grants = super().create(vals_list)
        grants._mep_sync_team()
        return grants

    def write(self, vals):
        before = {(g.sudo().project_id.native_id.id, g.sudo().user_id.id) for g in self}
        result = super().write(vals)
        self._mep_sync_team(before)
        return result
