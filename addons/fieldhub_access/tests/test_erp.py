# SPDX-License-Identifier: LGPL-3.0-or-later
"""Smoke tests on installations with the optional ERP applications."""
from odoo import Command, fields
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestBusinessFlows(TransactionCase):
    def test_orders_and_inventory(self):
        if not all(name in self.env for name in ('sale.order', 'purchase.order', 'stock.picking')):
            self.skipTest('Requires sales, purchasing and inventory')
        contact = self.env['res.partner'].create({'name': 'FieldHub test partner'})
        product = self.env['product.product'].create({
            'name': 'Site materials', 'type': 'consu', 'is_storable': True,
            'list_price': 20, 'standard_price': 10,
        })
        purchase = self.env['purchase.order'].create({
            'partner_id': contact.id,
            'order_line': [Command.create({
                'name': product.name, 'product_id': product.id, 'product_qty': 5,
                'uom_id': product.uom_id.id, 'price_unit': 10, 'date_planned': fields.Datetime.now(),
            })],
        })
        purchase.button_confirm()
        self.assertEqual(purchase.state, 'purchase')
        self.assertTrue(purchase.picking_ids)
        sale = self.env['sale.order'].create({
            'partner_id': contact.id,
            'order_line': [Command.create({
                'product_id': product.id, 'product_uom_qty': 2, 'price_unit': 20,
            })],
        })
        sale.action_confirm()
        self.assertEqual(sale.state, 'sale')
        self.assertTrue(sale.picking_ids)
        self.assertNotEqual(purchase.picking_ids, sale.picking_ids)

    def test_app_views(self):
        # Resolve the current form architecture and execute a list query per app.
        for model in ('crm.lead', 'hr.employee', 'hr.attendance', 'hr.expense',
                      'account.analytic.line', 'fleet.vehicle', 'maintenance.request',
                      'mrp.production', 'account.move', 'stock.picking', 'project.task',
                      'fieldhub.workspace', 'fieldhub.secure.project', 'fieldhub.invitation',
                      'fieldhub.work.package', 'fieldhub.membership'):
            if model in self.env:
                with self.subTest(model=model):
                    self.assertTrue(self.env[model].get_view(view_type='form')['arch'])
                    self.env[model].search_read([], ['id'], limit=1)
