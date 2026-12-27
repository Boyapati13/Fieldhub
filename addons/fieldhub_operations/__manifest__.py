{
    'name': 'FieldHub Construction Operations',
    'version': '20.0.1.0.0',
    'license': 'LGPL-3',
    'author': 'FieldHub',
    'depends': [
        'fieldhub_mep_field_finance', 'fieldhub_planning', 'project_stock_landed_costs',
        'stock_fleet', 'mrp_subcontracting', 'website_hr_recruitment', 'website_crm',
        'website_slides_survey', 'hr_skills_survey', 'attachment_indexation',
        'repair', 'product_expiry', 'purchase_product_matrix', 'cloud_storage',
    ],
    'post_init_hook': 'post_init_hook',
    'data': ['views.xml', 'desk.xml'],
    'assets': {'web.assets_backend': [
        'fieldhub_operations/static/src/desk.js',
        'fieldhub_operations/static/src/desk.xml',
        'fieldhub_operations/static/src/desk.scss',
    ]},
}
