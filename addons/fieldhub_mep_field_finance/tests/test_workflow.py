from datetime import datetime, time, timedelta

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.addons.account.tests.common import AccountTestInvoicingCommon

from .test_material import png


@tagged('post_install', '-at_install')
class TestWholeJob(AccountTestInvoicingCommon):
    """One job across project, planning, timesheets, purchase, inventory, site and accounting."""

    def test_job_costs_and_revenue_counted_once(self):
        env, company = self.env, self.env.company
        env.user.sudo().group_ids += self.env.ref('project.group_project_manager') + self.env.ref(
            'stock.group_stock_manager') + self.env.ref('purchase.group_purchase_manager') + self.env.ref(
            'hr.group_hr_manager') + self.env.ref('sales_team.group_sale_manager') + self.env.ref('fieldhub_access.group_master') + self.env.ref(
            'fieldhub_mep_field_finance.group_mep_finance')
        tech = env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Tech', 'login': 'job-tech', 'company_id': company.id, 'company_ids': [Command.set(company.ids)],
            'group_ids': [Command.set([env.ref('base.group_user').id,
                                       env.ref('fieldhub_mep_field_finance.group_mep_field_user').id])]})
        native = env['project.project'].create({'name': 'Job', 'company_id': company.id,
                                                'mep_user_ids': [Command.set(tech.ids)],
                                                'privacy_visibility': 'followers'})
        workspace = env['fieldhub.workspace'].create({'name': 'W', 'company_id': company.id, 'enabled': True})
        secure = env['fieldhub.secure.project'].create(
            {'name': 'Job', 'workspace_id': workspace.id, 'native_id': native.id, 'expected_revenue': 5000})
        package = env['fieldhub.work.package'].create({'name': 'Mech', 'project_id': secure.id})
        grant = env['fieldhub.membership'].create({'project_id': secure.id, 'user_id': tech.id, 'role': 'employee',
                                                   'package_ids': [Command.set(package.ids)]})
        # Sales: the contract value is entered once and becomes the BOQ.
        service = env['product.product'].create({'name': 'Valve installation', 'type': 'service',
                                                 'taxes_id': [Command.clear()]})
        sale = env['sale.order'].create({'partner_id': self.partner_a.id, 'project_id': native.id,
                                         'order_line': [Command.create({'product_id': service.id,
                                                                        'product_uom_qty': 10, 'price_unit': 500,
                                                                        'tax_ids': [Command.clear()]})]})
        sale.action_confirm()
        sale.action_mep_create_boq()
        sale.action_mep_create_boq()
        boq = env['mep.boq.line'].search([('sale_line_id', '=', sale.order_line.id)])
        self.assertEqual((len(boq), boq.contract_amount), (1, 5000))
        with self.assertRaises(UserError):
            sale._create_invoices()

        # Planning then timesheets: hours arrive on the shift, without a second labour cost.
        today = fields.Date.today()
        start = datetime.combine(today, time(8))
        shift = env['fieldhub.shift'].create({'name': 'Fit', 'package_id': package.id, 'member_id': grant.id,
                                              'start_at': start, 'end_at': start + timedelta(hours=8)})
        employee = env['hr.employee'].create({'name': 'Tech', 'user_id': tech.id, 'company_id': company.id,
                                              'hourly_cost': 30})
        timesheet = env['account.analytic.line'].create({'name': 'fit', 'project_id': native.id,
                                                         'employee_id': employee.id, 'date': today, 'unit_amount': 8})
        self.assertEqual((shift.worked, timesheet.amount), (8, 0))

        # Request, purchase, receive, bill, deliver, sign.
        vendor = env['res.partner'].create({'name': 'Vendor'})
        product = env['product.product'].create({'name': 'Valve', 'type': 'consu', 'is_storable': True,
                                                 'standard_price': 20,
                                                 'seller_ids': [Command.create({'partner_id': vendor.id, 'price': 20})]})
        request = env['mep.material.request'].with_user(tech).create(
            {'project_id': native.id, 'line_ids': [Command.create({'product_id': product.id, 'qty': 4})]})
        request.action_submit()
        buyer = request.with_user(self.env.user)
        buyer.action_check_stock()
        buyer.action_create_po()
        order = request.sudo().purchase_order_ids
        order.button_confirm()
        receipt = order.picking_ids
        receipt.move_ids.quantity = 4
        receipt.move_ids.picked = True
        receipt.button_validate()
        order.action_create_invoice()
        order.invoice_ids.invoice_date = today
        order.invoice_ids.action_post()
        buyer.action_deliver()
        delivery = request.sudo().picking_ids
        delivery.with_user(tech)._mep_sign('sig', png())
        self.assertEqual(request.sudo().state, 'signed')

        # Site capture by the technician on a FieldHub-protected project.
        result = env['mep.site.capture'].with_user(tech)._sync_batch([{
            'client_uuid': 'job-1', 'project_id': native.id,
            'labour_lines': [{'headcount': 1, 'hours': 8, 'day_rate': 240}],
            'material_lines': [{'product_id': product.id, 'qty': 4}],
            'progress_lines': [{'boq_line_id': boq.id, 'qty_done': 4}]}])
        self.assertEqual(result[0]['status'], 'posted', result)
        self.assertEqual(secure.actual_cost, 320, 'Labour 240 plus material 80, each once')

        # Progress claim to posted customer invoice.
        company.mep_retention_account_id = env['account.account'].create(
            {'name': 'Retention', 'code': 'RETJOB', 'account_type': 'asset_current'})
        bill = env['mep.ra.bill'].create({'project_id': native.id, 'partner_id': self.partner_a.id})
        bill.action_pull()
        bill.action_submit()
        bill.action_certify()
        bill.action_invoice()
        bill.invoice_id.action_post()
        secure.invalidate_recordset()
        self.assertEqual(bill.invoice_id.amount_total, 1900)
        self.assertEqual(sale.order_line.qty_invoiced, 4)
        self.assertEqual((secure.actual_revenue, secure.actual_cost), (2000, 320))
