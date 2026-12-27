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
snapshot = desk.overview()
assert snapshot['uid'] == env.uid and snapshot['cards']
assert any(card['area'] == 'Finance' for card in snapshot['cards'])
assert any(row['id'] == project.id and row['model'] == 'project.project'
           for row in desk.find('MEP integration check'))
for card in snapshot['cards']:
    env[card['model']].with_context(**card['context']).search(card['domain'], limit=1)
from odoo.exceptions import AccessError
try:
    desk.with_user(env.ref('base.public_user')).overview()
except AccessError:
    pass
else:
    raise AssertionError('Public workspace access')
env.cr.rollback()
print('FieldHub operations checks passed')
