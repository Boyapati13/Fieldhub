"""Exercise construction actions in Odoo shell, leaving no business data."""

project = env['project.project'].create({'name': 'MEP integration check', 'company_id': env.company.id})
other = project.copy()
for key in ('jobs', 'agreements', 'lots', 'batches', 'costs', 'files', 'repairs', 'fabrication'):
    action = getattr(project, 'action_fh_' + key)()
    env[action['res_model']].search(action['domain'], limit=1)

lead = env['crm.lead'].create({'name': 'Site enquiry', 'type': 'opportunity'})
assert lead.action_fh_setup()['context']['default_fh_lead_id'] == lead.id
project.fh_lead_id = lead
assert lead.action_fh_setup()['res_id'] == project.id
job = env['hr.job'].with_context(**project.action_fh_jobs()['context']).create({'name': 'MEP check'})
assert job.fh_project_id == project
assert job not in env['hr.job'].search(other.action_fh_jobs()['domain'])
task = env['project.task'].create({'name': 'Pump service', 'project_id': project.id, 'fh_service': True})
assert task.action_fh_repairs()['context']['default_fh_service_id'] == task.id
file = env['ir.attachment'].create({'name': 'Pump manual', 'res_model': 'project.task',
                                    'res_id': task.id, 'raw': b'pump'})
assert file in env['ir.attachment'].search(project.action_fh_files()['domain'])
assert file not in env['ir.attachment'].search(other.action_fh_files()['domain'])
desk = env['fieldhub.desk']
snapshot = desk.overview({'recent': [{'model': 'project.project', 'id': project.id},
                                    {'model': 'ir.config_parameter', 'id': 1}]})
assert [row['id'] for row in snapshot['recent']] == [project.id]
assert snapshot['uid'] == env.uid and snapshot['cards']
assert any(card['area'] == 'Finance' for card in snapshot['cards'])
assert any(row['id'] == project.id and row['model'] == 'project.project'
           for row in desk.find('MEP integration check'))
for card in snapshot['cards']:
    env[card['model']].with_context(**card['context']).search(card['domain'], limit=1)
from odoo.exceptions import AccessError, UserError
employee = env['res.users'].with_context(no_reset_password=True).create({
    'name': 'Workspace check', 'login': 'workspace-check-only',
    'group_ids': [(6, 0, [env.ref('base.group_user').id])]})
basic = desk.with_user(employee).overview()
assert not any(c['area'] in ('Finance', 'Administration') for c in basic['cards'])
assert not any(t['model'] == 'account.move' for t in basic['targets'])
todo = project.activity_schedule('mail.mail_activity_data_todo', user_id=env.uid, summary='Follow up')
try:
    desk.with_user(employee).activity(todo.id, 'done', str(todo.write_date))
except UserError:
    pass
else:
    raise AssertionError('Cross-user activity completion')
assert desk.activity(todo.id, 'tomorrow', str(todo.write_date))
assert desk.activity(todo.id, 'done', str(todo.write_date))
try:
    desk.with_user(env.ref('base.public_user')).overview()
except AccessError:
    pass
else:
    raise AssertionError('Public workspace access')
batch = project | other
scheduler = env['mail.activity.schedule'].with_context(
    active_model=batch._name, active_ids=batch.ids, active_id=project.id).create({
        'activity_type_id': env.ref('mail.mail_activity_data_todo').id,
        'activity_user_id': env.uid, 'summary': 'Batch follow-up check'})
assert scheduler.is_batch_mode
scheduler.action_schedule_activities()
assert all('Batch follow-up check' in p.activity_ids.mapped('summary') for p in batch)
try:
    desk.find('MEP', -1)
except AccessError:
    pass
else:
    raise AssertionError('Invalid search company')
env.cr.rollback()
print('FieldHub operations checks passed')
