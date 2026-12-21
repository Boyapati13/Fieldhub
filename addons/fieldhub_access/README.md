# FieldHub Access — development foundation

Install only in an isolated development database. No production deployment or security certification.

Master group manages workspace activation and administrator assignments. Company administrator group is scoped to enabled workspaces assigned by the master. Membership records carry project, role, authority level, expiry and explicit package grants. Authenticated JSON portal lists only active grants. Invitation tokens are random, hashed, expire after 24 hours, bound to an existing account and consumed under a database row lock. Token delivery and account provisioning are not implemented.

## Release blockers
- Verify installation and compatibility on branch 20.0.
- Build master and company admin screens, invitation email and account activation UI; disable public signup in deployment.
- Harden invitation mutation, reissue and revocation semantics; test concurrent acceptance and role escalation.
- Implement internal account provisioning, authority approval policies, tenant database provisioning and MFA.
- Integrate actual project, document, finance and attachment models; current secure project registry is separate from standard ERP projects. Existing ERP permissions are unchanged.
- Enforce package and project scope on every future endpoint, report, attachment and search. Current portal is a read-only JSON listing, not a full collaboration UI.
- Test cross-company isolation, disabled workspace, expiry, revoked memberships, direct RPC, token replay, unauthorized writes and concurrent requests.
- Audit inherited groups, native administrator privileges and all existing portal routes before production.
- Keep upstream copyright and license notices.

No runtime tests have been executed.
