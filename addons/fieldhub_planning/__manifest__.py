{
    'name': 'FieldHub Planning',
    'version': '20.0.1.2.0',
    'license': 'LGPL-3',
    'author': 'FieldHub',
    'depends': ['fieldhub_access', 'sale_timesheet', 'calendar', 'hr_holidays', 'project_sms',
                'project_todo', 'base_automation', 'project_purchase', 'project_stock', 'project_hr_expense'],
    'data': ['security/ir.access.csv', 'views.xml', 'portal.xml', 'advanced.xml', 'service.xml'],
    'application': True,
}
