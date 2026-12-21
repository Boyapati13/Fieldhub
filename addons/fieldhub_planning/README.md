# FieldHub Planning

Install `fieldhub_planning` on 20.0. In the private Codespace, start the updated container or run `bash .devcontainer/start.sh` after pulling while the old app is stopped. Restart after a module update. Production deployments need separate database backups, migrations, mail and worker configuration.

## First schedule

1. A master administrator enables a company workspace. Assign a company administrator with native project rights. Link a private project and create work packages in FieldHub. Use Project settings to enable milestones, dependencies or recurring tasks on the chosen project.
2. Invite staff to the appropriate packages. Workers must accept the invitation. Eligible roles include manager, employee, subcontractor, architect and engineer. A client or supplier cannot claim work.
3. Open FieldHub → Planning → Shifts. Pick a package and role, add a start and end, and optionally choose a template, worker, site, task or confirmed sales order. For an open shift leave the worker empty. To create from Sales, use Plan shift on a confirmed order.
4. Save as a draft. Auto-assign selects the first eligible member without a conflicting booking or approved leave linked to that login. Grant membership alone does not establish working hours, qualifications or overtime limits. Repeat creates dated draft copies. Calendar drag changes dates. In the list, select multiple drafts to publish together.
5. The weekly timeline at `/fieldhub/plan` displays hours, project tasks with planned start and deadline, and shift allocations. Drag draft bars to staff rows. Drop task bars on day headings. Copy previous week operates on all accessible active shifts from that week. Use once per target week. An existing booking may block the batch.
6. Workers use My schedule at `/fieldhub/schedule`. They can claim matching openings and release their own future shifts. Publication queues individual email links. Configure mail and scheduled jobs for delivery. The private Codespace disables cron. No live emails are needed for testing.
7. Enter worked and billable shift hours manually. These figures are distinct from native timesheets. Compare planned and recorded task hours in the timeline. For shift totals use the graph or pivot view. The default active filter excludes cancelled shifts.

## Feature coverage

Reference pages [Planning](https://www.odoo.com/app/planning-features) and [Project](https://www.odoo.com/app/project-features). Native means available in the Community modules or their dependencies. Availability alone does not certify every workflow.

| Area | FieldHub implementation | Boundaries |
|---|---|---|
| Staff, role, project, time | Calendar, list, filters, grouping, weekly bars, role and availability checks, drag assignment | No full resource optimiser or capacity forecast |
| Open work and repetition | Claim and release, reusable duration and role, daily, weekly or fortnightly drafts, previous week copies | Finite copies. No indefinite series or automatic shift swaps |
| Site dispatch | Site address, task and order links, personal daily itineraries in shift order | Opening a route explicitly shares addresses with Google Maps. No embedded live fleet tracking or route optimisation |
| Disconnected work | Already open timeline retains draft additions and edits in memory and attempts batch sync on reconnect | No offline cold start or durable local store. Keep tab open. Conflicts reject the batch |
| Schedule communications | Scoped portal, one-minute change checks while open and queued email on publish | Requires mail delivery. No device push guarantee |
| Planning analytics | Hours allocated, worked, billable, remaining and progress. Native charts, pivots and export facilities | Billing hours are entered, not automatically posted |
| Project essentials | Native stages, priorities, task properties, colours, labels, multi-project filters, responsive web UI, automation engine | Configure automation rules, mobile access and permissions per deployment |
| Project views | Native calendar, Kanban and list, spreadsheet import/export, batch actions. FieldHub weekly timeline with tasks, dependencies, progress and leave checks on drag | No full Enterprise Gantt or automatic critical path. Use Schedule after dependencies to align dates |
| Task lifecycle | Native email aliases, import, editor, assignees, followers, subtasks, repetition, milestones, personal tasks, shortcuts and archiving | Mail routing and per-project settings required. Website forms require optional website_project configuration |
| Support | Convert task into a support entry, retain task history, manage states in the ticket queue | Same project task and permissions. No independent Helpdesk service |
| Collaboration | Native activity log, files, messaging, editor, alerts, ratings, email and SMS templates, project visibility and portal tools | SMS requires service credits, calling requires a phone handler or telephony service. Private FieldHub projects deliberately restrict native sharing |
| Sales and invoicing | Community Sales, Project and Timesheets integrations for service orders, delivered time, milestones and invoicing | Configure products and billing rules. No verification of every invoice policy or reverse order flow |
| Reporting | Native task reports, updates, burndown, profitability, graph, pivot and timesheets. Manual cost/revenue variance and weekly planning summary | No ledger reconciliation of manual budgets or guaranteed parity with custom dashboard sharing |

## Verification

The integration workflow installs on PostgreSQL, runs the FieldHub test suites in a disposable database, checks browser execution and upgrades the modules. Before production, test with actual employee calendars, multiple companies, mail transport, DST changes, lost connections, concurrent claims and a staging copy of the accounting configuration.
