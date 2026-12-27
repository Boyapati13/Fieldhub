from . import operations, desk


def post_init_hook(env):
    # The FieldHub delivery flow uses the first warehouse of each workspace company.
    for company in env['fieldhub.workspace'].search([]).company_id:
        warehouse = env['stock.warehouse'].search([('company_id', '=', company.id)], limit=1)
        if warehouse.int_type_id:
            warehouse.int_type_id.dispatch_management = True
