# FieldHub administration

Install `fieldhub_access` on a fresh 20.0 database. It pulls in FieldHub Branding, Project, Portal and account activation. Configure HTTPS, the database base URL, outbound email, sender and mail queue. Disable public signup for invitation-only sites. Use a staging mailbox for validation.

## Set up the first company

1. Sign in as the initial database administrator. Installation grants that account FieldHub Master Administrator. Restrict this privilege to the platform owner. IT administrators with database or system rights remain privileged.
2. Create the company in Settings. Create its trusted administrator as an internal user with the correct allowed companies. Assign FieldHub Company Administrator and only the native project rights needed for their work.
3. Under FieldHub → Companies create and enable its workspace, select the administrators and set an optional expiry. Plan is a label, with no billing integration.
4. Create a private, company-owned project with visibility set to Team members only. As a company administrator with write access, link it in FieldHub → Projects. Add work packages with instructions suitable for external recipients.
5. Under Invitations choose one email, project, role, authority level, accessible packages and expiry. Email the invitation. A new login receives account activation and a separate 24-hour project code. Existing users keep their current login. Sign in at `/fieldhub` to redeem. Resending replaces the code. Cancel pending invitations independently.
6. Review assignments under Access grants. Archive a grant to remove project access. Reactivate the existing record for a returning recipient. Disabling a workspace stops FieldHub project access for all its members.

## Authority

Everyone sees their assigned project title and only explicitly assigned packages. Subcontractors and suppliers require packages. Clients can review. Managers, employees, engineers, architects, subcontractors and suppliers can submit updates. Managers, clients, engineers and architects can approve another person's submission with explicit delegation and sufficient authority. Level 1 is highest, 9 is lowest. A threshold of 3 accepts levels 1 through 3. Other members see only their own updates.

Project invitations provision restricted portal accounts, including for staff without existing logins. They never assign internal ERP licences, company administration or accounting permissions. External roles require portal users. Staff with existing internal accounts must already have the company in their allowed companies.

## Release boundaries

FieldHub grants cover the dedicated dashboard, shared briefs and progress updates. They do not publish native tasks or documents. Audit native permissions, followers, existing public links, attachments, messaging, independent ERP roles and installed extensions before connecting live projects. A workspace is not an isolated database. For unrelated tenants requiring database isolation, provision separate databases.

Run the FieldHub integration workflow on a clean PostgreSQL instance. It installs selected ERP applications, runs FieldHub test tags and upgrades both modules. This does not run every installed application's own test suite. Before production, exercise delivery, account activation, a second company, mobile and desktop sessions, translations and backup restoration in staging.
