# SPDX-License-Identifier: LGPL-3.0-or-later
from odoo import fields, http
from odoo.exceptions import AccessError, ValidationError
from odoo.http import request


class Schedule(http.Controller):
    @http.route('/fieldhub/schedule', type='http', auth='user', methods=['GET'])
    def schedule(self, **kw):
        items = []
        for s, grant in request.env['fieldhub.shift']._mine():
            items.append(dict(id=s.id, name=s.name, site=s.site, package=s.package_id.name,
                              project=s.project_id.name, start=fields.Datetime.context_timestamp(request.env.user, s.start_at).strftime('%a %d %b %Y %H:%M %Z'),
                              hours=s.hours, assigned=bool(s.member_id), future=s.start_at > fields.Datetime.now()))
        response = request.render('fieldhub_planning.schedule_page', dict(items=items, failed=kw.get('failed')))
        response.headers['Cache-Control'] = 'private, no-store'
        return response

    @http.route('/fieldhub/schedule/change', type='http', auth='user', methods=['POST'], csrf=True)
    def change(self, shift='', action='', **kw):
        try:
            with request.env.cr.savepoint():
                request.env['fieldhub.shift']._respond(int(shift), action)
        except (ValueError, AccessError, ValidationError, ExclusionViolation):
            return request.redirect('/fieldhub/schedule?failed=1')
        return request.redirect('/fieldhub/schedule')


from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo
from psycopg2.errors import ExclusionViolation


class Timeline(http.Controller):
    def _week(self, day):
        if not request.env.user.has_group('fieldhub_access.group_company_admin'):
            raise AccessError('Company administrator required.')
        zone = ZoneInfo(request.env.user.tz or 'UTC')
        try:
            date = datetime.strptime(day, '%Y-%m-%d').date() if day else datetime.now(zone).date()
            if not 1900 <= date.year <= 2099:
                raise ValueError()
        except ValueError:
            date = datetime.now(zone).date()
        monday = date - timedelta(days=date.weekday())
        return zone, datetime.combine(monday, time.min, tzinfo=zone)

    @http.route('/fieldhub/plan', type='http', auth='user', methods=['GET'])
    def plan(self, day='', **kw):
        zone, begin = self._week(day)
        utc = ZoneInfo('UTC')
        end = begin + timedelta(days=7)
        lo, hi = [dt.astimezone(utc).replace(tzinfo=None) for dt in (begin, end)]
        shifts = request.env['fieldhub.shift'].search([
            ('start_at', '<', hi), ('end_at', '>', lo), ('state', '!=', 'cancelled')])
        members = request.env['fieldhub.membership'].search([('role', 'not in', ['client','supplier'])])
        lanes = {0: dict(id=0, label='Open shifts', bars=[], total=0)}
        for grant in members | shifts.member_id:
            lanes[grant.id] = dict(id=grant.id, label=grant.user_id.name + ' · ' + grant.project_id.name, bars=[], total=0)
        for s in shifts:
            lane = lanes[s.member_id.id or 0]
            a, b = max(s.start_at, lo), min(s.end_at, hi)
            start, stop = [dt.replace(tzinfo=utc).astimezone(zone) for dt in (a,b)]
            lane['total'] += (b-a).total_seconds()/3600
            lane['bars'].append(dict(id=s.id, title=s.name, project=s.project_id.name, draft=s.state == 'draft',
                span=start.strftime('%a %H:%M')+' – '+stop.strftime('%a %H:%M'),
                left=(start-begin).total_seconds()/6048, width=max(0.2, (stop-start).total_seconds()/6048)))
        res = request.render('fieldhub_planning.plan_page', dict(
            week=str(begin.date()), prev=str((begin-timedelta(days=7)).date()), following=str(end.date()),
            days=[(begin+timedelta(days=i)).strftime('%a %d %b') for i in range(7)],
            lanes=list(lanes.values()), failed=kw.get('failed'), zone=str(zone)))
        res.headers['Cache-Control'] = 'private, no-store'
        return res

    @http.route('/fieldhub/plan/change', type='http', auth='user', methods=['POST'], csrf=True)
    def change(self, day='', command='', shift='', member='', **kw):
        zone, begin = self._week(day)
        target = '/fieldhub/plan?day=' + str(begin.date())
        try:
            with request.env.cr.savepoint():
                model = request.env['fieldhub.shift']
                if command == 'copy':
                    lo, hi = [(begin-timedelta(days=d)).astimezone(ZoneInfo('UTC')).replace(tzinfo=None) for d in (7,0)]
                    previous = model.search([('state', '!=', 'cancelled'), ('start_at','>=',lo), ('start_at','<',hi)])
                    for row in previous:
                        row._check_workspace()
                        start = row.start_at.replace(tzinfo=ZoneInfo('UTC')).astimezone(zone) + timedelta(days=7)
                        start = start.astimezone(ZoneInfo('UTC')).replace(tzinfo=None)
                        row.copy({'start_at': start, 'end_at': start+(row.end_at-row.start_at), 'state':'draft'})
                elif command == 'assign':
                    row = model.browse(int(shift)).exists()
                    if not row or row.state != 'draft':
                        raise AccessError('Draft required.')
                    grant = request.env['fieldhub.membership'].browse(int(member))
                    if int(member):
                        grant.check_access('read')
                    row.write({'member_id': grant.id or False})
                else:
                    raise AccessError('Invalid request.')
        except (ValueError, AccessError, ValidationError, ExclusionViolation):
            return request.redirect(target + '&failed=1')
        return request.redirect(target)
