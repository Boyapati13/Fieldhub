# Site material chain
- Sent quantity: `stock.move.line.quantity`. Signature: native `stock.picking.signature`.
- Job cost: one `account.analytic.line` per capture line, written at consumption. No analytic
  distribution on stock moves. Delivery posts no project cost.
- GL: left to Odoo stock valuation; no per-capture journal.
- Offline `/mep/site`: single-device queue only, not cross-device offline.
- Warehouse and purchasing use Odoo's own groups. Field users are the project's MEP site team.
- Damaged or missing quantity stays in site stock until the warehouse records a return or scrap.
