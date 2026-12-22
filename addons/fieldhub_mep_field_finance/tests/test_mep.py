from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestMep(TransactionCase):
    def setUp(self):
        super().setUp()
        self.project = self.env['project.project'].create({'name': 'Tower', 'company_id': self.env.company.id})
        self.product = self.env['product.product'].create({'name': 'Duct', 'standard_price': 10})
        self.boq = self.env['mep.boq.line'].create({'project_id': self.project.id, 'code': 'M1',
            'description': 'Duct', 'contract_qty': 100, 'unit_rate': 100})
        self.Capture = self.env['mep.site.capture']

    def payload(self):
        return {'client_uuid': 'abc', 'project_id': self.project.id,
                'material_lines': [{'product_id': self.product.id, 'qty': 3}],
                'progress_lines': [{'boq_line_id': self.boq.id, 'qty_done': 50}]}

    def cost(self):
        return sum(self.env['account.analytic.line'].search(
            [('account_id', '=', self.project.account_id.id)]).mapped('amount'))

    def test_queue_replay_is_idempotent(self):
        self.assertEqual(self.Capture._sync_batch([self.payload()])[0]['status'], 'posted')
        self.assertEqual(self.Capture._sync_batch([self.payload()])[0]['status'], 'duplicate')
        self.Capture.search([('client_uuid', '=', 'abc')]).action_submit()
        self.assertEqual((self.cost(), self.boq.qty_installed), (-30, 50))

    def test_failed_post_stays_queued(self):
        data = self.payload()
        data['progress_lines'][0]['qty_done'] = 500
        self.assertEqual(self.Capture._sync_batch([data])[0]['status'], 'error')
        self.assertEqual(self.Capture.search([('client_uuid', '=', 'abc')]).state, 'queued')
        self.assertEqual(self.boq.qty_installed, 0)

    def test_retention_with_advance(self):
        self.Capture._sync_batch([self.payload()])
        partner = self.env['res.partner'].create({'name': 'Client'})
        bill = self.env['mep.ra.bill'].create({'project_id': self.project.id, 'partner_id': partner.id,
                                               'advance_recovery': 500})
        bill.action_pull()
        bill.action_submit()
        bill.action_certify()
        self.assertEqual((bill.this_certificate, bill.retention_deduction, bill.net_payable), (5000, 250, 4250))
        ledger = self.env['mep.retention.ledger'].search([('project_id', '=', self.project.id)])
        self.assertEqual(ledger.retention_balance, 250)

    def test_prefab_posts_cost_once(self):
        asm = self.env['mep.prefab.assembly'].create({'name': 'Riser', 'project_id': self.project.id,
            'product_id': self.product.id, 'barcode': 'R1', 'assembly_cost': 900})
        for step in range(5):
            asm.scan('R1', step)
        asm.scan('R1', 4)
        self.assertEqual(self.cost(), -900)
        self.assertEqual(asm.install_task_id.state, '1_done')

    def test_finance_user_releases_retention(self):
        user = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Finance', 'login': 'mepfin@example.com', 'group_ids': [(6, 0, [
                self.env.ref('fieldhub_mep_field_finance.group_mep_finance').id])]})
        stage = self.env['project.project.stage'].create({'name': 'PC', 'mep_practical_completion': True})
        self.project.stage_id = stage
        account = self.env['account.account'].create({'name': 'Retention', 'code': 'RET900',
                                                      'account_type': 'asset_current'})
        self.env.company.mep_retention_account_id = account
        partner = self.env['res.partner'].create({'name': 'Client'})
        ledger = self.env['mep.retention.ledger'].create({'project_id': self.project.id, 'partner_id': partner.id})
        ledger.retention_held_to_date = 250
        self.assertEqual(ledger.contract_amount, 10000)
        self.boq.unit_rate = 200
        self.assertEqual(ledger.contract_amount, 20000)
        if not self.env['account.journal'].search_count([('type', '=', 'sale'), ('company_id', '=', self.env.company.id)]):
            self.env['account.journal'].create({'name': 'Sales', 'code': 'SAL', 'type': 'sale'})
        ledger.with_user(user).action_release()
        self.assertEqual(ledger.retention_balance, 0)
        self.assertTrue(ledger.release_invoice_id)
