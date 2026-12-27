import base64
import io

from PIL import Image

from odoo.exceptions import AccessError
from odoo.tests import HttpCase, TransactionCase, tagged


def png():
    out = io.BytesIO()
    Image.new('RGB', (60, 20), 'black').save(out, 'PNG')
    return base64.b64encode(out.getvalue()).decode()


def setup_chain(case, stock=10):
    env = case.env
    def user(login, *groups):
        return env['res.users'].with_context(no_reset_password=True).create({
            'name': login, 'login': login, 'password': login + '-pass-123', 'email': login + '@example.com',
            'group_ids': [(6, 0, [env.ref(g).id for g in ('base.group_user',) + groups])]})
    case.tech = user('tech', 'fieldhub_mep_field_finance.group_mep_field_user')
    case.other = user('tech2', 'fieldhub_mep_field_finance.group_mep_field_user')
    case.keeper = user('keeper', 'stock.group_stock_user')
    case.buyer = user('buyer', 'purchase.group_purchase_user')
    case.approver = user('lead', 'fieldhub_mep_field_finance.group_mep_field_approver')
    case.project = env['project.project'].create({'name': 'Plant', 'company_id': env.company.id,
                                                  'mep_user_ids': [(6, 0, case.tech.ids)]})
    case.product = env['product.product'].create({
        'name': 'Valve', 'type': 'consu', 'is_storable': True, 'standard_price': 10,
        'seller_ids': [(0, 0, {'partner_id': env['res.partner'].create({'name': 'Vendor'}).id})]})
    case.stock = env.company._mep_supply()
    if stock:
        env['stock.quant']._update_available_quantity(case.product, case.stock, stock)


class Chain:
    def request(self, qty=4):
        request = self.env['mep.material.request'].with_user(self.tech).create(
            {'project_id': self.project.id, 'line_ids': [(0, 0, {'product_id': self.product.id, 'qty': qty})]})
        request.action_submit()
        return request

    def deliver(self, request):
        keeper = request.with_user(self.keeper)
        keeper.action_check_stock()
        keeper.action_deliver()
        return request.sudo().picking_ids.sorted('id')[-1]

    def sign(self, picking, received=None, key='k1'):
        line = picking.sudo().move_ids.move_line_ids
        payload = {'client_uuid': key, 'picking_id': picking.id, 'signature': png(), 'lines': []}
        if received is not None:
            payload['lines'] = [{'move_line_id': line.id, 'received_qty': received, 'note': '1 damaged'}]
        return self.env['mep.material.request'].with_user(self.tech)._sync_one('delivery_sign', payload)

    def cost_lines(self):
        return self.env['account.analytic.line'].search([('account_id', '=', self.project.account_id.id)])


@tagged('post_install', '-at_install')
class TestMaterialChain(TransactionCase, Chain):
    def setUp(self):
        super().setUp()
        setup_chain(self)

    def test_request_deliver_sign_consume_reverse(self):
        request = self.request()
        picking = self.deliver(request)
        self.assertEqual((picking.state, picking.mep_request_id), ('done', request))
        self.assertFalse(self.env['account.analytic.line'].search_count([('name', 'ilike', 'Valve')]))
        with self.assertRaises(AccessError):
            picking.with_user(self.keeper).write({'signature': png()})
        self.assertFalse(self.env['stock.picking'].with_user(self.tech).has_access('write'))
        pending = picking.copy()
        pending.action_confirm()
        with self.assertRaises(AccessError):
            pending.with_user(self.tech).button_validate()
        self.assertNotEqual(pending.state, 'done')
        pending.action_cancel()
        first, again = self.sign(picking), self.sign(picking)
        self.assertEqual(first['status'], 'signed', first)
        self.assertEqual(first['attachment_id'], again['attachment_id'])
        self.assertTrue(picking.is_signed)
        self.assertEqual(request.state, 'signed')
        self.assertEqual(self.env['ir.attachment'].search_count(
            [('res_model', '=', 'stock.picking'), ('res_id', '=', picking.id), ('mimetype', '=', 'application/pdf')]), 1)

        payload = {'client_uuid': 'c1', 'project_id': self.project.id,
                   'material_lines': [{'product_id': self.product.id, 'qty': 3}]}
        Capture = self.env['mep.site.capture'].with_user(self.tech)
        self.assertEqual(Capture._sync_batch([payload])[0]['status'], 'posted')
        self.assertEqual(Capture._sync_batch([payload])[0]['status'], 'duplicate')
        capture = self.env['mep.site.capture'].search([('client_uuid', '=', 'c1')])
        line, cost = capture.material_lines, self.cost_lines()
        self.assertEqual((len(cost), cost.amount), (1, -30))
        self.assertEqual(cost.mep_move_id, line.delivery_consumed_move_id)
        self.assertEqual(cost.mep_move_line_id, picking.move_ids.move_line_ids)
        self.assertEqual(line.material_request_line_id, request.sudo().line_ids)
        self.assertEqual(self.project.mep_onsite_qty, 1)
        capture.with_user(self.approver).action_reject()
        self.assertFalse(self.cost_lines())
        self.project.invalidate_recordset()
        self.assertEqual(self.project.mep_onsite_qty, 4)

    def test_partial_receipt_stays_open(self):
        request = self.request()
        picking = self.deliver(request)
        self.assertEqual(self.sign(picking, received=3)['status'], 'signed')
        self.assertEqual((request.state, request.sudo().has_shortfall), ('delivered', True))
        self.assertEqual(picking.move_ids.move_line_ids.mep_received_qty, 3)
        second = self.deliver_again(request)
        self.sign(second, key='k2')
        self.assertEqual(request.state, 'signed')

    def deliver_again(self, request):
        request.with_user(self.keeper).action_deliver()
        return request.sudo().picking_ids.sorted('id')[-1]

    def test_prepare_dispatch(self):
        request = self.request()
        keeper = request.with_user(self.keeper)
        keeper.action_check_stock()
        result = keeper.with_context(mep_prepare_dispatch=True).action_deliver()
        picking = request.sudo().picking_ids
        self.assertEqual(picking.id, result['res_id'])
        self.assertEqual(picking.project_id, self.project)
        self.assertNotEqual(picking.state, 'done')
        from odoo.exceptions import UserError
        with self.assertRaises(UserError):
            keeper.action_deliver()
        picking.move_ids.picked = True
        picking.button_validate()
        self.assertEqual(request.state, 'delivered')
        self.assertEqual(len(request.sudo().picking_ids), 1)

    def test_alternative_quote_tracks_shortage(self):
        request = self.request(qty=15)
        keeper = request.with_user(self.keeper)
        keeper.action_check_stock()
        keeper.action_create_po()
        original = request.sudo().purchase_order_ids
        vendors = self.env['res.partner'].create([{'name': 'Valve A'}, {'name': 'Valve B'}])
        self.env['purchase.alternative.create'].with_user(self.buyer).create({
            'origin_po_id': original.id,
            'partner_ids': [(6, 0, vendors.ids)],
        }).action_create_alternative()
        alternatives = request.sudo().purchase_order_ids - original
        self.assertEqual(original.project_id, self.project)
        self.assertTrue(all(po.project_id == self.project for po in alternatives))
        self.assertEqual(set(alternatives.partner_id.ids), set(vendors.ids))
        self.assertEqual(request.state, 'shortage')
        winner = alternatives[0].with_user(self.buyer)
        prompt = winner.button_confirm()
        self.assertEqual(prompt['res_model'], 'purchase.alternative.warning')
        self.assertEqual(request.state, 'shortage')
        self.env[prompt['res_model']].with_user(self.buyer).with_context(
            **prompt['context']).create({}).action_cancel_alternatives()
        self.assertEqual(winner.state, 'purchase')
        self.assertEqual(original.state, 'cancel')
        self.assertEqual(request.state, 'ordered')

    def test_shortage_purchase_then_deliver(self):
        request = self.request(qty=15)
        keeper = request.with_user(self.keeper)
        keeper.action_check_stock()
        self.assertEqual(request.state, 'shortage')
        keeper.action_notify_purchasing()
        keeper.action_create_po()
        order = request.sudo().purchase_order_ids
        self.assertEqual(order.order_line.product_qty, 5)
        order.with_user(self.buyer).button_confirm()
        self.assertEqual(request.state, 'ordered')
        receipt = order.picking_ids
        receipt.move_ids.quantity = 5
        receipt.move_ids.picked = True
        receipt.button_validate()
        picking = self.deliver(request)
        self.assertEqual(picking.move_ids.quantity, 15)
        self.sign(picking)
        self.assertEqual(request.state, 'signed')

    def test_access_boundaries(self):
        request = self.request()
        picking = self.deliver(request)
        self.assertFalse(self.env['mep.material.request'].with_user(self.other).search([]))
        for user in (self.keeper, self.other):
            with self.assertRaises(AccessError):
                picking.with_user(user)._mep_sign('x', png())
        company = self.env['res.company'].create({'name': 'Elsewhere'})
        self.keeper.write({'company_ids': [(6, 0, company.ids)], 'company_id': company.id})
        self.assertFalse(self.env['mep.material.request'].with_user(self.keeper).search([]))


@tagged('post_install', '-at_install')
class TestMaterialBrowser(HttpCase, Chain):
    browser_size = '820x1180'

    def test_offline_signature(self):
        setup_chain(self)
        picking = self.deliver(self.request())
        self.browser_js('/mep/site', '''(async () => {
            const wait = async (test) => { for (let i = 0; i < 80; i++) { if (await test()) return; await new Promise(r => setTimeout(r, 100)); } throw new Error('timeout ' + test + ' ' + document.body.innerText); };
            Object.defineProperty(navigator, 'onLine', {configurable: true, get: () => false});
            const pad = document.querySelector('canvas'), box = pad.getBoundingClientRect();
            const at = (type, x) => pad.dispatchEvent(new PointerEvent(type, {clientX: box.left + x, clientY: box.top + 20}));
            at('pointerdown', 10); at('pointermove', 90); at('pointerup', 90);
            [...document.querySelectorAll('button')].find(b => b.textContent === 'Sign delivery').click();
            await wait(() => document.querySelector('#status').textContent.includes('1 waiting'));
            delete navigator.onLine;
            dispatchEvent(new Event('online'));
            await wait(() => document.querySelector('#status').textContent.includes('All sent'));
            console.log('test successful');
        })().catch(e => console.error(e));''', login='tech',
            ready="document.querySelector('canvas') !== null")
        self.assertTrue(picking.is_signed)

    def test_offline_capture_with_photo(self):
        setup_chain(self)
        self.env.company.mep_day_rate = 80
        self.browser_js('/mep/site', '''(async () => {
            const wait = async (test) => { for (let i = 0; i < 80; i++) { if (test()) return; await new Promise(r => setTimeout(r, 100)); } throw new Error('timeout ' + document.body.innerText); };
            const canvas = Object.assign(document.createElement('canvas'), {width: 40, height: 30});
            const blob = await new Promise(r => canvas.toBlob(r, 'image/png'));
            const files = new DataTransfer(); files.items.add(new File([blob], 'a.png', {type: 'image/png'}));
            document.querySelector('#photos').files = files.files;
            document.querySelector('#workers').value = 2;
            document.querySelector('#hours').value = 8;
            Object.defineProperty(navigator, 'onLine', {configurable: true, get: () => false});
            document.querySelector('#capture').click();
            await wait(() => document.querySelector('#status').textContent.includes('1 waiting'));
            delete navigator.onLine;
            dispatchEvent(new Event('online'));
            await wait(() => document.querySelector('#status').textContent.includes('All sent'));
            console.log('test successful');
        })().catch(e => console.error(e));''', login='tech',
            ready="document.querySelector('#cproject option') !== null")
        capture = self.env['mep.site.capture'].search([('project_id', '=', self.project.id)])
        self.assertEqual((capture.state, len(capture.photo_ids), capture.labour_lines.cost), ('posted', 1, 160))
