# SPDX-License-Identifier: LGPL-3.0-or-later
from datetime import datetime, time, timedelta
import hashlib
from zoneinfo import ZoneInfo
from psycopg2.errors import ExclusionViolation
from urllib.parse import urlencode
from .planning import STAFF
from odoo import fields, http
from odoo.exceptions import AccessError, ValidationError
from odoo.http import request


class Schedule(http.Controller):
    @http.route('/fieldhub/schedule', type='http', auth='user', methods=['GET'], website=True)
    def schedule(self, **kw):
        items = []
        itineraries = {}
        zone = ZoneInfo(request.env.user.tz or 'UTC')
        for s, grant in request.env['fieldhub.shift']._mine():
            local = s.start_at.replace(tzinfo=ZoneInfo('UTC')).astimezone(zone)
            if s.member_id and s.site:
                itineraries.setdefault(local.date().isoformat(), []).append(s.site)
            items.append(dict(id=s.id, name=s.name, site=s.site, package=s.package_id.name,
                              project=s.project_id.name, start=local.strftime('%a %d %b %Y %H:%M %Z'),
                              hours=s.hours, assigned=bool(s.member_id), future=s.start_at > fields.Datetime.now()))
        routes = []
        for date, sites in itineraries.items():
            for i in range(0, len(sites), 4):
                group = sites[i:i+4]
                query = dict(api=1, destination=group[-1], travelmode='driving')
                if len(group) > 1:
                    query['waypoints'] = '|'.join(group[:-1])
                routes.append((date, ' → '.join(group), 'https://www.google.com/maps/dir/?'+urlencode(query)))
        response = request.render('fieldhub_planning.schedule_page', dict(items=items, routes=routes, version=hashlib.sha256(repr(items).encode()).hexdigest(), failed=kw.get('failed')))
        response.headers['Cache-Control'] = 'private, no-store'
        return response

    @http.route('/fieldhub/schedule/change', type='http', auth='user', methods=['POST'], csrf=True, website=True)
    def change(self, shift='', action='', **kw):
        try:
            with request.env.cr.savepoint():
                request.env['fieldhub.shift']._respond(int(shift), action)
        except (ValueError, AccessError, ValidationError, ExclusionViolation):
            return request.redirect('/fieldhub/schedule?failed=1')
        return request.redirect('/fieldhub/schedule')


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

    @http.route('/fieldhub/plan', type='http', auth='user', methods=['GET'], website=True)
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
        drafts = [dict(id=s.id, name=s.name, package=s.package_id.id, role=s.role,
                       start=s.start_at.replace(tzinfo=utc).astimezone(zone).strftime('%Y-%m-%dT%H:%M'),
                       hours=s.hours, version=s.write_date.isoformat()) for s in shifts if s.state == 'draft']
        packages = [(p.id, p.project_id.name+' / '+p.name) for p in request.env['fieldhub.work.package'].search([])]
        tasks = request.env['project.task'].search([('fh_start','<',hi), ('date_deadline','>',lo),
            ('project_id','in',request.env['fieldhub.secure.project'].search([]).native_id.ids)])
        task_bars = []
        for task in tasks:
            a, b = max(task.fh_start, lo), min(task.date_deadline, hi)
            if a >= b:
                continue
            start, stop = [dt.replace(tzinfo=utc).astimezone(zone) for dt in (a,b)]
            task_bars.append(dict(name=task.name, project=task.project_id.name, id=task.id,
                left=(start-begin).total_seconds()/6048, width=max(0.2, (stop-start).total_seconds()/6048),
                planned=task.allocated_hours, actual=task.effective_hours, percent=round(task.progress*100),
                blocked_by=', '.join(task.depend_on_ids.mapped('name')),
                dates=start.strftime('%a %H:%M')+' – '+stop.strftime('%a %H:%M')))
        res = request.render('fieldhub_planning.plan_page', dict(
            allocated=round(sum(lane['total'] for lane in lanes.values()),1), open_count=len(lanes[0]['bars']),
            published=len(shifts.filtered(lambda r: r.state == 'published')),
            week=str(begin.date()), prev=str((begin-timedelta(days=7)).date()), following=str(end.date()),
            days=[(begin+timedelta(days=i)).strftime('%a %d %b') for i in range(7)],
            lanes=list(lanes.values()), tasks=task_bars, drafts=drafts, packages=packages, roles=STAFF, failed=kw.get('failed'), zone=str(zone)))
        res.headers['Cache-Control'] = 'private, no-store'
        return res

    @http.route('/fieldhub/plan/change', type='http', auth='user', methods=['POST'], csrf=True, website=True)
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
                elif command == 'move_task':
                    record = request.env['project.task'].browse(int(shift)).exists()
                    if not record or not record.fh_start or not record.date_deadline:
                        raise AccessError('Select a scheduled task.')
                    record.check_access('write')
                    project = request.env['fieldhub.secure.project'].search([('native_id','=',record.project_id.id)], limit=1)
                    if not project or not 0 <= int(member) <= 6:
                        raise AccessError('Outside the project schedule.')
                    project._check_workspace()
                    utc = ZoneInfo('UTC')
                    local = record.fh_start.replace(tzinfo=utc).astimezone(zone)
                    dest = begin + timedelta(days=int(member))
                    start = local.replace(year=dest.year, month=dest.month, day=dest.day).astimezone(utc).replace(tzinfo=None)
                    end = start + (record.date_deadline-record.fh_start)
                    if any(d and d > start for d in record.depend_on_ids.mapped('date_deadline')):
                        raise ValidationError('Dependency conflict.')
                    if request.env['hr.leave'].sudo().search_count([
                            ('employee_id.user_id','in',record.user_ids.ids), ('state','=','validate'),
                            ('date_from','<',end), ('date_to','>',start)]):
                        raise ValidationError('Time off conflict.')
                    record.write({'fh_start':start, 'date_deadline':end})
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

    @http.route('/fieldhub/plan/save', type='http', auth='user', methods=['POST'], csrf=True, website=True)
    def save(self, payload='', **kw):
        import json
        zone, _ = self._week('')
        try:
            edits = json.loads(payload)
            if not isinstance(edits, list) or not 1 <= len(edits) <= 100:
                raise ValueError()
            with request.env.cr.savepoint():
                request.env['fieldhub.shift']._save_drafts(edits, zone)
        except (AccessError, ValidationError, ValueError, TypeError, KeyError, OverflowError, ExclusionViolation):
            return request.make_json_response({'saved': False}, status=409)
        return request.make_json_response({'saved': True})
