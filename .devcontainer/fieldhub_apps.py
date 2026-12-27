"""Resolve additive FieldHub app selections without importing or starting Odoo."""
import argparse
from pathlib import Path

PHASE1 = (
    "purchase_alternative", "purchase_requisition", "attachment_indexation",
    "auth_password_policy", "auth_timeout",
)
OPTIONS = {
    "construction": ("fieldhub_operations",),
    "web": ("website", "website_blog", "im_livechat", "website_forum"),
    "hiring": ("hr_recruitment", "website_hr_recruitment", "hr_recruitment_survey"),
    "training": ("survey", "website_slides", "website_slides_survey"),
    "operations": (
        "stock_landed_costs", "stock_fleet", "mrp_subcontracting", "product_expiry",
        "purchase_product_matrix", "product_margin", "sale_mrp_margin",
    ),
    "services": ("repair", "website_sale", "stock_dropshipping"),
    "storage": ("cloud_storage_azure", "cloud_storage_google"),
    "calendar": ("google_calendar", "microsoft_calendar"),
    "identity": ("auth_oauth", "auth_ldap"),
    "finance": ("account_debit_note", "account_payment_interco", "account_edi", "account_peppol"),
}


def resolve(selection):
    allowed = set(PHASE1).union(*OPTIONS.values())
    names = {name.strip() for name in selection.split(",") if name.strip()}
    if unknown := names - allowed:
        raise ValueError("Unknown FieldHub options: " + ", ".join(sorted(unknown)))
    # Existing construction databases keep their current login policy.
    if 'fieldhub_operations' in names:
        return sorted(names.union(PHASE1[:3]))
    return sorted(names.union(PHASE1))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="show individual module choices")
    parser.add_argument("--file", type=Path, help="optional comma-separated choices")
    parser.add_argument("--extra", default="", help="additional comma-separated choices")
    args = parser.parse_args()
    if args.list:
        for label, modules in {"default": PHASE1, **OPTIONS}.items():
            print(label, ", ".join(modules), sep=": ")
    else:
        text = args.file.read_text() if args.file and args.file.exists() else ""
        try:
            print(",".join(resolve(text + "," + args.extra)))
        except ValueError as exc:
            parser.error(str(exc))
