"""Post-upgrade smoke checks for the disposable integration database."""
import io
from reportlab.pdfgen import canvas
from odoo.tools.binary import BinaryBytes

required = {
    "purchase_alternative", "purchase_requisition", "attachment_indexation",
    "auth_password_policy", "auth_timeout", "purchase_alternative_stock",
    "purchase_requisition_stock", "auth_password_policy_signup", "auth_password_policy_portal",
}
installed = set(env["ir.module.module"].search([("state", "=", "installed")]).mapped("name"))
assert required <= installed, required - installed
assert "requisition_id" in env["purchase.order"]._fields
assert "alternative_po_ids" in env["purchase.order"]._fields
assert "lock_timeout_inactivity" in env["res.groups"]._fields
assert "minlength" in env["res.users"].get_password_policy()
pdf = io.BytesIO()
page = canvas.Canvas(pdf)
page.drawString(72, 720, "FieldHubValveIndex")
page.save()
data = BinaryBytes(pdf.getvalue(), "test.pdf")
assert "FieldHubValveIndex" in env["ir.attachment"]._index(data, "application/pdf")
