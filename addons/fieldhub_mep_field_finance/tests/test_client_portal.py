from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import HttpCase, tagged
from odoo.tools.binary import BinaryBytes

from .test_material import png


@tagged('post_install', '-at_install')
class TestClientPortal(HttpCase):
    def test_client_sees_shared_updates_and_signs_variation(self):
        env = self.env

        def portal_user(login):
            return env['res.users'].with_context(no_reset_password=True).create({
                'name': login, 'login': login, 'password': login + '-pass-123', 'email': login + '@example.com',
                'group_ids': [Command.set([env.ref('base.group_portal').id])]})
        client, stranger = portal_user('buyer-a'), portal_user('buyer-b')
        office = env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Office', 'login': 'portal-office', 'group_ids': [Command.set([
                env.ref('fieldhub_access.group_company_admin').id,
                env.ref('fieldhub_mep_field_finance.group_mep_field_approver').id])]})
        workspace = env['fieldhub.workspace'].create({'name': 'W', 'company_id': env.company.id, 'enabled': True,
                                                      'admin_ids': [Command.link(office.id)]})
        wizard = env['mep.project.setup'].with_user(office).create(
            {'name': 'Villa', 'workspace_id': workspace.id, 'partner_id': client.partner_id.id, 'packages': 'MEP'})
        project = env['project.project'].browse(wizard.action_create()['res_id'])
        package = env['fieldhub.work.package'].search([('project_id.native_id', '=', project.id)])

        product = env['product.product'].create({'name': 'Pipe', 'standard_price': 1})
        capture = env['mep.site.capture'].create({
            'project_id': project.id, 'note': 'INTERNAL-ONLY',
            'material_lines': [Command.create({'product_id': product.id, 'qty': 1})]})
        capture.action_submit()
        photo = env['ir.attachment'].create({'name': 'p.jpg', 'raw': BinaryBytes(b'\xff\xd8\xffphoto'),
                                             'res_model': capture._name, 'res_id': capture.id})
        capture._set({'photo_ids': [Command.set(photo.ids)]})
        page = '/my/construction/%s' % project.id
        picture = '%s/photo/%s/%s' % (page, capture.id, photo.id)

        self.authenticate('buyer-a', 'buyer-a-pass-123')
        self.assertEqual(self.url_open(page).status_code, 404, 'Not shared yet')
        project.mep_client_portal = True
        self.assertEqual(self.url_open(picture).status_code, 404)
        capture.with_user(office).write({'client_note': 'Pipework started'})
        capture.with_user(office).action_share_client()
        body = self.url_open(page).text
        self.assertIn('Pipework started', body)
        self.assertNotIn('INTERNAL-ONLY', body)
        self.assertEqual(self.url_open(picture).status_code, 200)

        variation = env['fieldhub.site.record'].with_user(office).create(
            {'name': 'Extra socket', 'package_id': package.id, 'kind': 'variation'})
        variation.action_issue()
        variation.write({'outcome': 'approved'})
        variation.action_answer()
        variation.write({'client_value': 200})
        order = env['sale.order'].browse(variation.action_send_to_client()['res_id'])
        with self.assertRaises(UserError):
            variation.action_add_to_contract()
        order.action_quotation_sent()
        self.assertIn('Review and sign', self.url_open(page).text)
        self.make_jsonrpc_request('/my/orders/%s/accept' % order.id, {
            'access_token': order._portal_ensure_token(), 'name': 'Buyer', 'signature': png()})
        self.env.invalidate_all()
        self.assertEqual(order.state, 'sale')
        self.assertEqual(variation.sudo().mep_boq_line_id.contract_amount, 200)
        self.assertIn('Signed', self.url_open(page).text)

        self.authenticate('buyer-b', 'buyer-b-pass-123')
        self.assertEqual(self.url_open(page).status_code, 404)
        self.assertEqual(self.url_open(picture).status_code, 404)
        self.assertNotIn('Villa', self.url_open('/my/construction').text)
