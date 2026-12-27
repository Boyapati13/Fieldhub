{
    'name': 'FieldHub Branding',
    'author': 'FieldHub',
    'version': '20.0.1.0.0',
    'summary': 'Construction ERP visual identity',
    'license': 'LGPL-3',
    'depends': ['web'],
    'data': ['views/branding.xml'],
    'assets': {
        'web.assets_frontend': ['fieldhub_branding/static/src/scss/branding.scss'],
        'web.assets_backend': [
            'fieldhub_branding/static/src/scss/branding.scss',
            'fieldhub_branding/static/src/workspace.js',
            'fieldhub_branding/static/src/workspace.xml',
        ],
    },
    'installable': True,
    'application': False,
}
