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
