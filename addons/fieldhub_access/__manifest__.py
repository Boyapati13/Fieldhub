{
    'name': 'FieldHub Access',
    'author': 'FieldHub',
    'version': '20.0.2.0.0',
    'license': 'LGPL-3',
    'depends': ['project', 'auth_signup', 'portal', 'fieldhub_branding'],
    'data': ['security/groups.xml', 'security/ir.access.csv',
             'views/admin.xml', 'views/portal.xml'],
    'application': True,
}
