# FieldHub module rollout

Codespaces startup installs Purchase Alternative, Purchase Agreements, Attachment
Indexation, Password Policy and Auth Timeout. Existing databases receive missing
modules on the next startup. The installer leaves existing policy values alone.
Odoo supplies the initial password policy. Inactivity timeouts are configured per
group. Test them on a site tablet before enabling a limit.

Use an isolated Codespace with a disposable database for evaluation. Before a
real rollout, back up PostgreSQL and the corresponding filestore together.
Changes to the selected list are additive. Removing a selection never uninstalls
modules. Restore the matching backup and code revision for a full rollback.

## Choose later modules

List supported names and preview an example without modifying the database.

    python3 .devcontainer/fieldhub_apps.py --list
    python3 .devcontainer/fieldhub_apps.py --extra website,hr_recruitment

For a persistent selection put comma-separated module names on one line in
~/.fieldhub/optional-apps. Alternatively, pass a selection to one startup.

    FIELDHUB_APPS=website,hr_recruitment bash .devcontainer/start.sh

Odoo resolves dependencies and automatic integrations. Website can enable CRM
and project forms. Online jobs, course certifications and other integrations
may appear automatically when their parents are present. Check portal permissions
and branding before publishing. Calendar, identity, email, cloud storage and
payment services still need provider configuration. Select localizations and
payment providers separately in Odoo for each company.

## Acceptance checks

1. Submit a site material request with a shortage. Create its RFQ. As a buyer,
   use the Odoo alternative wizard to copy products to another vendor. Check
   both quotes on the request. Confirm the alternative and check the request
   becomes ordered. Receipt and site delivery remain separate steps.
2. Open Purchase Agreements and check blanket orders and purchase templates.
3. Upload a text PDF and check its indexed content. The parser does not perform
   OCR and the rollout does not bulk reindex historical attachments.
4. Review the minimum password length and group timeout controls. No passwords
   are reset by the upgrade.
5. On a disposable database, run startup twice, then select stock_fleet and
   verify that only the missing selection and its dependencies are added.

Run python3 .devcontainer/test_fieldhub_apps.py for selection checks. The
integration workflow runs the FieldHub test tags and post-upgrade smoke checks.
