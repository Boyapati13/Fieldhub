# SPDX-License-Identifier: LGPL-3.0-or-later
ROLES = [('manager', 'Project manager'), ('employee', 'Employee'), ('client', 'Client'),
         ('subcontractor', 'Subcontractor'), ('engineer', 'Engineer'),
         ('architect', 'Architect'), ('supplier', 'Supplier')]


def permitted(role, level, action, threshold, delegated, assigned):
    if not assigned or not 1 <= level <= 9 or role not in dict(ROLES):
        return False
    if action == 'view':
        return True
    if action == 'submit':
        return role in {'manager', 'employee', 'subcontractor', 'engineer', 'architect', 'supplier'}
    if action == 'approve':
        return delegated and role in {'manager', 'client', 'engineer', 'architect'} and level <= threshold
    return False


TRADES = [('mechanical', 'Mechanical / HVAC'), ('electrical', 'Electrical'), ('plumbing', 'Plumbing / Drainage'),
          ('fire', 'Fire protection'), ('elv', 'ELV / Controls'), ('solar', 'Solar / Renewables'), ('lifts', 'Lifts'),
          ('civil', 'Civil / Concrete'), ('steel', 'Structural steel'), ('masonry', 'Masonry'),
          ('carpentry', 'Carpentry / Joinery'), ('finishes', 'Finishes'), ('roofing', 'Roofing / Waterproofing'),
          ('facade', 'Facade / Glazing'), ('earthworks', 'Earthworks'), ('external', 'External works'), ('other', 'Other')]
