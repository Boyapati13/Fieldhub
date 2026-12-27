import base64
import io
import uuid

from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from odoo import api, fields, models, Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools.binary import BinaryBytes
from odoo.tools import file_open

WAREHOUSE, PURCHASING = 'stock.group_stock_user', 'purchase.group_purchase_user'
FIELD = 'fieldhub_mep_field_finance.group_mep_field_user'
SIGN = {'signature', 'mep_signed_by', 'mep_signed_on', 'mep_signed_pdf', 'mep_sign_uuid'}


class Company(models.Model):
    _inherit = 'res.company'
    mep_supply_location_id = fields.Many2one('stock.location', string='Site supply location',
                                             domain=[('usage', '=', 'internal')])
    mep_consumption_location_id = fields.Many2one('stock.location', string='Site consumption location',
                                                  domain=[('usage', '=', 'production')])

    def _mep_warehouse(self):
        warehouse = self.env['stock.warehouse'].sudo().search([('company_id', '=', self.id)], limit=1)
        if not warehouse:
            raise UserError(self.env._('Create a warehouse for this company first.'))
        return warehouse

    def _mep_supply(self):
        return self.sudo().mep_supply_location_id or self._mep_warehouse().lot_stock_id

    def _mep_consumption(self):
        company = self.sudo()
        if not company.mep_consumption_location_id:
            company.mep_consumption_location_id = self.env['stock.location'].sudo().create(
                {'name': 'MEP site consumption', 'usage': 'production', 'company_id': company.id})
        return company.mep_consumption_location_id


class Project(models.Model):
    _inherit = 'project.project'
    mep_site_location_id = fields.Many2one('stock.location', string='Site stock location', copy=False)
    mep_delivered_qty = fields.Float('Delivered to site', compute='_mep_stock')
    mep_consumed_qty = fields.Float('Consumed', compute='_mep_stock')
    mep_onsite_qty = fields.Float('On site', compute='_mep_stock')

    def _mep_company(self):
        return self.sudo().company_id or self.env.company

    def _mep_site(self):
        project = self.sudo()
        if not project.mep_site_location_id:
            company = self._mep_company()
            project.mep_site_location_id = self.env['stock.location'].sudo().create({
                'name': project.name, 'usage': 'internal', 'company_id': company.id,
                'location_id': company._mep_warehouse().view_location_id.id})
        return project.mep_site_location_id

    def _mep_stock(self):
        Line = self.env['stock.move.line'].sudo()
        for project in self:
            site = project.sudo().mep_site_location_id
            total = lambda field: sum(Line.search([(field, '=', site.id), ('state', '=', 'done')])
                                      .mapped('quantity_product_uom')) if site else 0
            project.mep_delivered_qty = total('location_dest_id')
            project.mep_consumed_qty = total('location_id')
            project.mep_onsite_qty = project.mep_delivered_qty - project.mep_consumed_qty

    def action_mep_site_stock(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': self.env._('Site stock'), 'res_model': 'stock.quant',
                'view_mode': 'list', 'domain': [('location_id', '=', self.sudo().mep_site_location_id.id)]}


class Request(models.Model):
    _name = 'mep.material.request'
    _description = 'Site material request'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    name = fields.Char(compute='_name_', store=True)
    project_id = fields.Many2one('project.project', required=True)
    company_id = fields.Many2one(related='project_id.company_id', store=True)
    package_id = fields.Many2one('fieldhub.work.package')
    requested_by = fields.Many2one('res.users', readonly=True, default=lambda s: s.env.user)
    request_date = fields.Date(required=True, default=fields.Date.context_today)
    required_by = fields.Date()
    note = fields.Text()
    client_uuid = fields.Char(required=True, copy=False, default=lambda s: str(uuid.uuid4()))
    line_ids = fields.One2many('mep.material.request.line', 'request_id', copy=True)
    state = fields.Selection([(s, s.replace('_', ' ').title()) for s in (
        'draft', 'submitted', 'stock_checked', 'shortage', 'ordered', 'delivered', 'signed', 'cancelled')],
        default='draft', readonly=True, copy=False, tracking=True)
    purchase_order_ids = fields.Many2many('purchase.order', readonly=True, copy=False)
    picking_ids = fields.One2many('stock.picking', 'mep_request_id', readonly=True)
    capture_line_ids = fields.Many2many('mep.capture.material', compute='_captures', compute_sudo=True)
    has_shortfall = fields.Boolean(compute='_shortfall', compute_sudo=True)
    _uuid = models.Constraint('UNIQUE(client_uuid)', 'This request was already received.')

    @api.depends('project_id', 'request_date')
    def _name_(self):
        for r in self:
            r.name = 'MR %s %s' % (r.project_id.sudo().name or '', r.request_date or '')

    def _captures(self):
        for r in self:
            r.capture_line_ids = self.env['mep.capture.material'].search(
                [('material_request_line_id', 'in', r.line_ids.ids)])

    @api.depends('picking_ids.move_ids.move_line_ids.mep_received_qty', 'picking_ids.signature')
    def _shortfall(self):
        for r in self:
            r.has_shortfall = any(l.mep_received_qty < l.quantity for p in r.picking_ids if p.is_signed
                                  for l in p.move_ids.move_line_ids)

    @api.model_create_multi
    def create(self, vals_list):
        if any({'state', 'requested_by', 'purchase_order_ids', 'picking_ids'} & v.keys() for v in vals_list):
            raise AccessError(self.env._('Status is set by the workflow.'))
        return super().create(vals_list)

    def write(self, vals):
        if {'state', 'requested_by', 'purchase_order_ids', 'picking_ids', 'client_uuid'} & vals.keys():
            raise AccessError(self.env._('Status is set by the workflow.'))
        if {'project_id', 'line_ids', 'package_id'} & vals.keys() and any(r.state != 'draft' for r in self):
            raise UserError(self.env._('Submitted requests are locked.'))
        return super().write(vals)

    def _set(self, state):
        return super(Request, self).write({'state': state})

    def _lock(self, states, group=None):
        self.ensure_one()
        self.check_access('read')
        if group and not any(self.env.user.has_group(g) for g in group.split(',')):
            raise AccessError(self.env._('You do not have the role for this step.'))
        self.env.cr.execute('SELECT id FROM mep_material_request WHERE id=%s FOR UPDATE', [self.id])
        self.invalidate_recordset()
        if self.state not in states:
            raise UserError(self.env._('This step is not available.'))

    def action_submit(self):
        self._lock(('draft',))
        self.check_access('write')
        if not self.line_ids:
            raise ValidationError(self.env._('Add at least one item.'))
        self._set('submitted')

    def action_cancel(self):
        self._lock(('draft', 'submitted', 'stock_checked', 'shortage'))
        if not self.env.user.has_group(WAREHOUSE):
            self.check_access('write')
        if any(p.state != 'cancel' for p in self.sudo().picking_ids):
            raise UserError(self.env._('Cancel the open site transfer first.'))
        self._set('cancelled')

    def action_check_stock(self):
        self._lock(('submitted', 'stock_checked', 'shortage', 'ordered'), WAREHOUSE)
        short = any(l.qty_to_order > 0 for l in self.line_ids)
        self.sudo()._set('shortage' if short else 'stock_checked')

    def action_notify_purchasing(self):
        self._lock(('shortage',), WAREHOUSE)
        company = self.sudo().project_id._mep_company()
        buyers = self.env.ref(PURCHASING).sudo().all_user_ids.filtered(lambda u: company in u.company_ids)
        if not buyers:
            raise UserError(self.env._('No purchasing user in this company.'))
        for user in buyers:
            self.sudo().activity_schedule('mail.mail_activity_data_todo', user_id=user.id,
                                          summary=self.env._('Material shortage'))

    def action_create_po(self):
        self._lock(('shortage',), WAREHOUSE + ',' + PURCHASING)
        request = self.sudo()
        if request.purchase_order_ids.filtered(lambda o: o.state != 'cancel'):
            raise UserError(self.env._('A purchase order is already linked.'))
        by_vendor = {}
        for line in request.line_ids.filtered(lambda l: l.qty_to_order > 0):
            seller = line.product_id.seller_ids[:1]
            if not seller:
                raise UserError(self.env._('Set a vendor on %s.', line.product_id.display_name))
            by_vendor.setdefault(seller.partner_id, []).append(line)
        company = request.project_id._mep_company()
        orders = self.env['purchase.order'].sudo().with_company(company).create([{
            'partner_id': vendor.id, 'company_id': company.id, 'origin': request.name,
            'mep_site_purchase': True, 'project_id': request.project_id.id,
            'order_line': [Command.create({'product_id': l.product_id.id, 'product_qty': l.qty_to_order})
                           for l in lines]} for vendor, lines in by_vendor.items()])
        super(Request, request).write({'purchase_order_ids': [Command.set(orders.ids)]})

    def _link_alternative_quotes(self, original, quotes):
        # The buyer can read requests but only this workflow may edit PO links.
        self._lock(('shortage',), PURCHASING)
        if original not in self.sudo().purchase_order_ids or any(
                po.company_id != original.company_id for po in quotes):
            raise UserError(self.env._('The quote does not match the material request.'))
        super(Request, self.sudo()).write({
            'purchase_order_ids': [Command.link(po.id) for po in quotes],
        })

    def action_deliver(self):
        """Send what is available now; call again for the remainder."""
        self._lock(('stock_checked', 'shortage', 'ordered', 'delivered'), WAREHOUSE)
        request = self.sudo()
        company = request.project_id._mep_company()
        if any(p.state not in ('done', 'cancel') for p in request.picking_ids):
            raise UserError(self.env._('Finish or cancel the open site transfer first.'))
        source, site = company._mep_supply(), request.project_id._mep_site()
        free, moves = {}, []
        for line in request.line_ids:
            product = line.product_id.with_company(company)
            free.setdefault(product.id, product.with_context(location=source.id).free_qty
                            if product.is_storable else float('inf'))
            qty = min(line._remaining(), max(free[product.id], 0))
            if qty <= 0:
                continue
            free[product.id] -= qty
            moves.append(Command.create({
                'product_id': product.id, 'product_uom_qty': qty, 'uom_id': product.uom_id.id,
                'location_id': source.id, 'location_dest_id': site.id, 'mep_request_line_id': line.id}))
        if not moves:
            raise UserError(self.env._('Nothing available to deliver.'))
        picking = self.env['stock.picking'].with_company(company).create({
            'picking_type_id': company._mep_warehouse().int_type_id.id, 'location_id': source.id,
            'location_dest_id': site.id, 'mep_request_id': self.id, 'origin': request.name, 'project_id': request.project_id.id, 'move_ids': moves})
        picking.action_confirm()
        if self.env.context.get('mep_prepare_dispatch'):
            picking.action_assign()
            return dict(type='ir.actions.act_window', res_model='stock.picking',
                        res_id=picking.id, view_mode='form')
        for move in picking.move_ids:
            move.quantity = move.product_uom_qty
            move.picked = True
        picking.with_context(skip_backorder=True).button_validate()
        if picking.state != 'done':
            raise UserError(self.env._('Complete the delivery details (lot or serial) in Inventory.'))


    @api.model
    def _sync_one(self, kind, data):
        key = data.get('client_uuid') if isinstance(data, dict) else None
        try:
            if not key:
                raise ValidationError(self.env._('client_uuid is required.'))
            with self.env.cr.savepoint():
                if kind == 'delivery_sign':
                    picking = self.env['stock.picking'].browse(int(data['picking_id']))
                    attachment = picking._mep_sign(key, data.get('signature'), data.get('lines') or [],
                                                   data.get('signed_on'))
                    return {'client_uuid': key, 'status': 'signed', 'attachment_id': attachment.id,
                            'pdf_url': '/mep/delivery/%s/pdf' % picking.id}
                if self.search_count([('client_uuid', '=', key)]):
                    return {'client_uuid': key, 'status': 'duplicate'}
                vals = {k: data[k] for k in ('project_id', 'required_by', 'note') if data.get(k)}
                vals.update(client_uuid=key, line_ids=[Command.create(
                    {'product_id': l['product_id'], 'qty': l['qty']}) for l in data['lines']])
                self.create(vals).action_submit()
                return {'client_uuid': key, 'status': 'submitted'}
        except (UserError, AccessError, ValueError, TypeError, KeyError) as e:
            return {'client_uuid': key, 'status': 'error', 'error': str(e)}

    def _after_signature(self):
        if all(p.state == 'cancel' or p.is_signed for p in self.picking_ids) and all(l._remaining() <= 0 for l in self.line_ids):
            self._set('signed')


class RequestLine(models.Model):
    _name = 'mep.material.request.line'
    _description = 'Material request line'
    _rec_name = 'product_id'
    request_id = fields.Many2one('mep.material.request', required=True, ondelete='cascade')
    product_id = fields.Many2one('product.product', required=True, domain=[('type', '=', 'consu')])
    qty = fields.Float(required=True)
    uom = fields.Many2one(related='product_id.uom_id', string='Unit')
    boq_line_id = fields.Many2one('mep.boq.line')
    notes = fields.Char()
    stock_available = fields.Float(compute='_stock', compute_sudo=True)
    qty_to_order = fields.Float(compute='_stock', compute_sudo=True)
    line_state = fields.Selection([('available', 'Available'), ('shortage', 'Shortage')],
                                  compute='_stock', compute_sudo=True)
    _positive = models.Constraint('CHECK(qty > 0)', 'Quantity must be positive.')

    def _remaining(self):
        moves = self.env['stock.move'].sudo().search([('mep_request_line_id', '=', self.id), ('state', '=', 'done')])
        arrived = sum((l.mep_received_qty if m.picking_id.is_signed else l.quantity)
                      for m in moves for l in m.move_line_ids)
        return self.qty - arrived

    @api.depends('product_id', 'qty', 'request_id.project_id')
    def _stock(self):
        for l in self:
            company = l.request_id.project_id._mep_company()
            product = l.product_id.with_company(company)
            l.stock_available = product.with_context(location=company._mep_supply().id).free_qty
            short = max(l._remaining() - l.stock_available, 0) if product.is_storable else 0
            l.qty_to_order, l.line_state = short, 'shortage' if short else 'available'

    def _draft(self):
        if not self.env.su and any(l.request_id.state != 'draft' for l in self):
            raise UserError(self.env._('Submitted requests are locked.'))

    @api.constrains('boq_line_id', 'request_id')
    def _boq(self):
        if any(l.boq_line_id and l.boq_line_id.sudo().project_id != l.request_id.sudo().project_id for l in self):
            raise ValidationError(self.env._('The BOQ line belongs to another project.'))

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines._draft()
        return lines

    def write(self, vals):
        self._draft()
        res = super().write(vals)
        self._draft()
        return res

    def unlink(self):
        self._draft()
        return super().unlink()


class Picking(models.Model):
    _inherit = 'stock.picking'
    mep_request_id = fields.Many2one('mep.material.request', readonly=True, copy=False, index=True)
    mep_signed_by = fields.Many2one('res.users', readonly=True, copy=False)
    mep_signed_on = fields.Datetime(readonly=True, copy=False)
    mep_signed_pdf = fields.Many2one('ir.attachment', readonly=True, copy=False)
    mep_sign_uuid = fields.Char(copy=False, groups='base.group_system')

    def write(self, vals):
        if not self.env.su and SIGN & vals.keys() and any(p.mep_request_id for p in self):
            raise AccessError(self.env._('Site deliveries are signed by the site technician.'))
        if SIGN & vals.keys() and any(p.sudo().mep_signed_pdf for p in self):
            raise UserError(self.env._('A signed delivery note cannot be changed.'))
        return super().write(vals)

    def _action_done(self):
        for request in self.sudo().mep_request_id:
            request._lock(('stock_checked', 'shortage', 'ordered', 'delivered'))
        result = super()._action_done()
        for request in self.filtered(lambda p: p.state == 'done').sudo().mep_request_id:
            request._set('delivered')
        return result

    def _attach_sign(self):
        # Site deliveries get one note, with received quantities, from _mep_sign.
        if self.mep_request_id:
            return True
        return super()._attach_sign()

    def action_mep_push(self):
        self.ensure_one()
        users = self.sudo().mep_request_id.project_id.mep_user_ids
        for user in users:
            self.sudo().activity_schedule('mail.mail_activity_data_todo', user_id=user.id,
                                          summary=self.env._('Sign the site delivery: /mep/site'))

    def _mep_check_technician(self):
        picking = self.sudo()
        if not (self.env.user.has_group(FIELD) and picking.mep_request_id
                and self.env.user in picking.mep_request_id.project_id.mep_user_ids):
            raise AccessError(self.env._('Only a technician on this project can do this.'))
        return picking

    def _mep_sign(self, key, signature, lines=(), signed_on=None):
        self.ensure_one()
        picking = self._mep_check_technician()
        self.env.cr.execute('SELECT id FROM stock_picking WHERE id=%s FOR UPDATE', [self.id])
        picking.invalidate_recordset()
        if picking.mep_signed_pdf:
            if picking.mep_sign_uuid != key:
                raise UserError(self.env._('This delivery is already signed.'))
            return picking.mep_signed_pdf
        if picking.state != 'done' or not key:
            raise UserError(self.env._('This delivery cannot be signed.'))
        image = base64.b64decode((signature or '').split(',')[-1])
        if not image.startswith(b'\x89PNG') or len(image) > 2_000_000:
            raise ValidationError(self.env._('A PNG signature is required.'))
        move_lines = picking.move_ids.move_line_ids
        given = {int(l['move_line_id']): l for l in lines}
        if set(given) - set(move_lines.ids):
            raise ValidationError(self.env._('Unknown delivery line.'))
        for line in move_lines:
            data = given.get(line.id, {})
            received = float(data.get('received_qty', line.quantity))
            if not 0 <= received <= line.quantity:
                raise ValidationError(self.env._('Received quantity must be between zero and the quantity sent.'))
            line.write({'mep_received_qty': received, 'mep_received_note': data.get('note') or False})
        stamp = fields.Datetime.to_datetime(signed_on.replace('T', ' ')[:19]) if signed_on else fields.Datetime.now()
        values = {'signature': BinaryBytes(image), 'mep_signed_by': self.env.uid,
                  'mep_signed_on': stamp, 'mep_sign_uuid': key}
        picking.write(values)
        attachment = self.env['ir.attachment'].sudo().create({
            'name': 'Delivery note %s.pdf' % picking.name.replace('/', '-'), 'raw': BinaryBytes(picking._mep_pdf(image)),
            'mimetype': 'application/pdf', 'res_model': 'stock.picking', 'res_id': picking.id})
        picking.write({'mep_signed_pdf': attachment.id})
        picking.mep_request_id._after_signature()
        return attachment

    def _mep_pdf(self, image):
        out = io.BytesIO()
        pdf = canvas.Canvas(out)
        y = 800

        def text(value):
            nonlocal y
            if y < 140:
                pdf.showPage()
                y = 800
            pdf.drawString(40, y, value[:105])
            y -= 16

        with file_open('web/static/img/fieldhub-192x192.png', 'rb') as handle:
            pdf.drawImage(ImageReader(Image.open(io.BytesIO(handle.read()))), 495, 765, width=60, height=60,
                          preserveAspectRatio=True, mask='auto')
        text(self.env._('Site delivery note %s', self.name))
        text(self.env._('Project: %s', self.mep_request_id.project_id.name))
        for line in self.move_ids.move_line_ids:
            text(self.env._('%(product)s: sent %(sent)s, received %(got)s %(note)s',
                            product=line.product_id.display_name, sent=line.quantity,
                            got=line.mep_received_qty, note=line.mep_received_note or ''))
        text(self.env._('Signed by %(user)s at %(time)s UTC', user=self.mep_signed_by.name,
                        time=self.mep_signed_on))
        pdf.drawImage(ImageReader(io.BytesIO(image)), 40, max(y - 90, 30), width=200, height=80,
                      preserveAspectRatio=True, mask='auto')
        pdf.save()
        return out.getvalue()


class Attachment(models.Model):
    _inherit = 'ir.attachment'

    def _mep_signed_guard(self):
        if not self.env.su and self.env['stock.picking'].sudo().search_count(
                [('mep_signed_pdf', 'in', self.ids)], limit=1):
            raise UserError(self.env._('A signed delivery note cannot be changed.'))

    def write(self, vals):
        self._mep_signed_guard()
        return super().write(vals)

    def unlink(self):
        self._mep_signed_guard()
        return super().unlink()


class Move(models.Model):
    _inherit = 'stock.move'
    mep_request_line_id = fields.Many2one('mep.material.request.line', copy=True, index=True)

    @api.model
    def _prepare_merge_moves_distinct_fields(self):
        return super()._prepare_merge_moves_distinct_fields() + ['mep_request_line_id']


class MoveLine(models.Model):
    _inherit = 'stock.move.line'
    mep_received_qty = fields.Float('Received', compute='_received', store=True, readonly=False, copy=False)
    mep_received_note = fields.Char('Discrepancy note', copy=False)

    @api.depends('quantity')
    def _received(self):
        for l in self:
            l.mep_received_qty = l.quantity

    def write(self, vals):
        if not self.env.su and {'mep_received_qty', 'mep_received_note'} & vals.keys() and any(
                l.picking_id.mep_request_id for l in self):
            raise AccessError(self.env._('Received quantities are confirmed by the site technician.'))
        if not self.env.su and {'quantity', 'product_id'} & vals.keys() and any(
                l.picking_id.sudo().mep_signed_pdf for l in self):
            raise UserError(self.env._('A signed delivery note cannot be changed.'))
        return super().write(vals)


class PurchaseLine(models.Model):
    _inherit = 'purchase.order.line'

    @api.depends('order_id.mep_site_purchase')
    def _compute_analytic_distribution(self):
        super()._compute_analytic_distribution()
        # The site capture posts consumption. Keep other analytic dimensions intact.
        for line in self.filtered(lambda l: l.order_id.mep_site_purchase and l.product_id.type == 'consu'):
            account = line.order_id.project_id.account_id
            if not account or not line.analytic_distribution:
                continue
            distribution = {}
            for key, share in line.analytic_distribution.items():
                remainder = ','.join(i for i in key.split(',') if i != str(account.id))
                if remainder:
                    distribution[remainder] = distribution.get(remainder, 0) + share
            line.analytic_distribution = distribution or False


class AlternativeQuote(models.TransientModel):
    _inherit = 'purchase.alternative.create'

    def _get_alternative_values(self):
        values = super()._get_alternative_values()
        if self.origin_po_id.project_id:
            for vals in values:
                vals['project_id'] = self.origin_po_id.project_id.id
                vals['mep_site_purchase'] = self.origin_po_id.mep_site_purchase
        return values

    def action_create_alternative(self):
        self.ensure_one()
        original = self.origin_po_id
        if not original:
            return super().action_create_alternative()
        original.check_access('read')
        requests = self.env['mep.material.request'].search([
            ('purchase_order_ids', 'in', original.ids), ('state', '=', 'shortage')])
        if not requests:
            return super().action_create_alternative()
        before = original.purchase_group_id.order_ids
        action = super().action_create_alternative()
        created = original.purchase_group_id.order_ids - before - original
        for request in requests:
            request._link_alternative_quotes(original, created)
        return action


class Order(models.Model):
    _inherit = 'purchase.order'

    mep_site_purchase = fields.Boolean('Cost materials on site consumption', readonly=True, copy=False)

    def button_confirm(self):
        res = super().button_confirm()
        requests = self.env['mep.material.request'].sudo().search(
            [('purchase_order_ids', 'in', self.filtered(lambda o: o.state == 'purchase').ids),
             ('state', '=', 'shortage')])
        requests._set('ordered')
        return res


class Analytic(models.Model):
    _inherit = 'account.analytic.line'
    mep_capture_id = fields.Many2one('mep.site.capture', readonly=True, index=True)
    mep_capture_line_id = fields.Many2one('mep.capture.material', readonly=True)
    mep_move_id = fields.Many2one('stock.move', readonly=True)
    mep_move_line_id = fields.Many2one('stock.move.line', readonly=True)


class CaptureMaterial(models.Model):
    _inherit = 'mep.capture.material'
    material_request_line_id = fields.Many2one('mep.material.request.line', readonly=True, copy=False)
    delivery_move_line_id = fields.Many2one('stock.move.line', readonly=True, copy=False)
    delivery_consumed_move_id = fields.Many2one('stock.move', readonly=True, copy=False)

    def _mep_consume(self):
        """Create the consumption move for one posted capture line."""
        self.ensure_one()
        line = self.sudo()
        capture = line.capture_id
        project, company = capture.project_id, capture.project_id._mep_company()
        if line.product_id.type != 'consu' or not line.qty:
            return
        site = project._mep_site()
        delivered = self.env['stock.move.line'].sudo().search(
            [('location_dest_id', '=', site.id), ('product_id', '=', line.product_id.id),
             ('state', '=', 'done'), ('picking_id.mep_request_id', '!=', False)], order='id desc', limit=1)
        source = company._mep_supply() if line.source == 'warehouse' else site
        move = self._mep_move(source, company._mep_consumption(), line.qty)
        used = delivered if source == site else delivered.browse()
        line.write({'delivery_consumed_move_id': move.id, 'delivery_move_line_id': used.id,
                    'material_request_line_id': used.move_id.mep_request_line_id.id})

    def _mep_move(self, source, destination, qty, origin=False):
        line = self.sudo()
        company = line.capture_id.project_id._mep_company()
        move = self.env['stock.move'].sudo().with_company(company).create({
            'product_id': line.product_id.id, 'product_uom_qty': qty, 'uom_id': line.product_id.uom_id.id,
            'location_id': source.id, 'location_dest_id': destination.id, 'company_id': company.id,
            'origin': line.capture_id.display_name, 'origin_returned_move_id': origin})
        move._action_confirm()
        move.quantity = qty
        move.picked = True
        move._action_done()
        if move.state != 'done':
            raise UserError(self.env._('The stock movement could not be completed.'))
        return move
