"""Commit a completed Mine workspace to the owner's durable walk history."""
from copy import deepcopy
import json

from research.lab_domain import uid, now
from research.mine_walk import business_time
from .walk_records import TERMINAL, task_record, summary


def source_trip(app,session,task):
    tid=task.get('classic_trip_id')
    if not tid:return None
    if app.accounts and not app.database.conn.execute(
            'SELECT 1 FROM trips WHERE id=? AND owner=?',(tid,session['owner'])).fetchone():return None
    try:
        return app.store.get(tid).to_dict()
    except KeyError:return None


def active_source(session,task):
    if task.get('classic_trip_id'):return session.get('trip_id')==task['classic_trip_id']
    return session.get('mine_task')==(task.get('simulation_of') or task['id'])


def release_source(lab,session,task,canonical):
    """Simulation must never complete or abandon an already real walk."""
    if task.get('classic_trip_id'):
        if not task.get('simulation_of') or canonical and canonical['status']=='PLANNED' and (
                task.get('classic_revision')==canonical['state_revision']):
            return task['classic_trip_id'],None
        return None,None
    if not task.get('simulation_of'):return None,task['id']
    try:base=lab.store.get(task['simulation_of'])
    except KeyError:return None,None
    if base.get('mine_status')=='ready' and (not task.get('simulation_base_version') or
            base['active_version']==task['simulation_base_version']):return None,base['id']
    return None,None


def finish_walk(lab,app,session,owner,tid,revision):
    """No provider requests. Account archive + Classic completion are atomic.

    The account record is durable even if the lab process is interrupted
    immediately after commit; bootstrap/history reconciliation can repair
    the lab copy without replaying visits or finalizing a new active walk.
    """
    lab.check_owner(owner,tid)
    with lab.lock:
        s=lab.store.get(tid)
        if tid in lab.busy:raise ValueError('task_busy')
        if s['revision']!=revision and s.get('mine_status')!='ended':raise ValueError('stale_task_revision')
        if s.get('mine_status') not in ('walking','ended'):raise ValueError('walk_not_started')
        lab.busy.add(tid)
    expected=s['revision']
    unchanged=False
    try:
        def commit():
            nonlocal unchanged
            if app.accounts and session['owner']!=owner:raise ValueError('inactive_walk')
            canonical=source_trip(app,session,s)
            rid='trip:'+s['classic_trip_id'] if s.get('classic_trip_id') and not s.get('simulation_of') else (
                ('simulation:' if s.get('simulation_of') else 'mine:')+tid)
            existing=app.accounts.walk_record(session,rid) if app.accounts else (
                app.selected_record(session) if app.selected_record(session) and app.selected_record(session)['id']==rid else None)
            if existing:
                # A retry after a committed end must not select or detach a
                # different, newly started walk.
                if s.get('mine_status')=='ended' and s.get('settlement')==existing and (s.get('job') or {}).get('status')=='done':
                    unchanged=True;return existing
                s.update(mine_status='ended',settlement=existing,summary=summary(existing),active_discovery=False,
                         branch=None,branch_preview=None,current_node=None)
                return existing
            matches=active_source(session,s)
            if not matches and s['mine_status']!='ended' and not s.get('simulation_of'):raise ValueError('inactive_walk')
            if s.get('classic_trip_id') and not s.get('simulation_of') and s['mine_status']!='ended':
                if not canonical or canonical['status']!='ACTIVE' or canonical['state_revision']!=s['classic_revision']:
                    raise ValueError('stale_task_revision')
                method=app.trips.finish_trip if not canonical['remaining_poi_ids'] and canonical['visited_poi_ids'] else app.trips.abandon_trip
                # Keep the original event replay contract, including explicit
                # finish after terminal arrival and early abandonment.
                method(canonical['trip_id'],expected_revision=canonical['state_revision'])
                canonical=source_trip(app,session,s)
            clear_trip,clear_mine=release_source(lab,session,s,canonical) if matches else (None,None)
            if s['mine_status']=='walking':lab.dispatch(s,'end',{'_canonical_trip':canonical})
            else:
                record=task_record(s,canonical=canonical)
                s.update(settlement=record,summary=summary(record),active_discovery=False,current_node=None)
            select=matches or bool(s.get('simulation_of') and not (session.get('trip_id') or session.get('mine_task')))
            record=app.archive_walk(session,s['settlement'],clear_trip=clear_trip,clear_mine=clear_mine,select=select)
            s.update(settlement=record,summary=summary(record))
            return record
        record=app.request(session,commit)
        if unchanged:return s
        s['job']={'id':uid('job'),'action':'end','status':'done','started_at':now(),'map_calls':0}
        try:lab.store.save(s,expected)
        except ValueError:
            if not app.accounts:raise
            # The owner-visible archive has already committed. Do not rerun
            # terminal events; a subsequent read can use the saved record.
            s['revision']=lab.store.get(tid)['revision']
            getattr(lab,'recovered_walk_owners',set()).discard(owner)
        return s
    finally:
        with lab.lock:lab.busy.discard(tid)


def recover_walk_records(lab,app,session):
    """Lazily migrate existing ended tasks, including old simulator runs.

    Only the latest ended run for a still-current *unstarted* source may
    release that source. Never archive another owner's data, change a live
    Classic trip, or detach a plan that was explicitly reopened later.
    """
    if not app.accounts:return
    owner=session['owner']
    with lab.lock:
        recovered=getattr(lab,'recovered_walk_owners',set())
        if owner in recovered:return
        with lab.store.db() as c:
            rows=c.execute('''SELECT t.id,COALESCE(CASE WHEN json_extract(t.data,'$.job.action')='end'
                    THEN json_extract(t.data,'$.job.started_at') END,t.updated) AS state_time,json_extract(t.data,'$.mine_status'),
                    json_extract(t.data,'$.simulation_of'),json_extract(t.data,'$.classic_trip_id')
                FROM lab_tasks t JOIN mine_owners o ON o.task_id=t.id WHERE o.owner=?
                AND json_extract(t.data,'$.mine_status') IN ('ended','walking')
                ORDER BY state_time DESC''',(owner,)).fetchall()
        # A newer in-progress simulation of this same source takes priority.
        latest={}
        for task_id,updated,status,base,classic in rows:
            latest.setdefault(('classic',classic) if classic else ('mine',base or task_id),task_id)
        ended=[r for r in rows if r[2]=='ended'][:200]
        with app.database.transaction():
            app.accounts.sync(session)
            if session['owner']!=owner:return
            # Repair the lab copy if a process stopped after the account
            # transaction committed, before saving the terminal task.
            for task_id,_,status,base,classic in rows:
                if status!='walking' or task_id in lab.busy:continue
                rid='trip:'+classic if classic and not base else ('simulation:' if base else 'mine:')+task_id
                record=app.accounts.walk_record(session,rid)
                if record and record.get('task_id')==task_id:
                    s=lab.store.get(task_id)
                    s.update(mine_status='ended',settlement=record,summary=summary(record),active_discovery=False,
                             branch=None,branch_preview=None,current_node=None,
                             job={'id':uid('job'),'action':'end','status':'done','started_at':now(),'map_calls':0})
                    lab.store.save(s,s['revision'])
            for task_id,ended_update,_,base,classic in reversed(ended):
                if task_id in lab.busy:continue
                rid='trip:'+classic if classic and not base else ('simulation:' if base else 'mine:')+task_id
                if app.accounts.walk_record(session,rid):continue
                s=lab.store.get(task_id)
                canonical=source_trip(app,session,s)
                # Old real Classic terminal records may be recovered only
                # when their canonical status is actually terminal.
                if classic and not base and (not canonical or canonical['status'] not in TERMINAL):continue
                if not s.get('summary') and not s.get('settlement'):continue
                record=task_record(s,canonical=canonical)
                key=('classic',classic) if classic else ('mine',base or task_id)
                matches=active_source(session,s) and latest.get(key)==task_id
                if matches and base:
                    with lab.store.db() as c:
                        source=c.execute('SELECT updated FROM lab_tasks WHERE id=?',(base,)).fetchone()
                    if source and source[0]>ended_update:matches=False
                clear_trip,clear_mine=release_source(lab,session,s,canonical) if matches else (None,None)
                saved=app.archive_walk(session,record,clear_trip=clear_trip,clear_mine=clear_mine,
                                       select=bool(matches and (clear_trip or clear_mine)))
                s.update(settlement=saved,summary=summary(saved))
                lab.store.save(s,s['revision'])
        recovered.add(owner);lab.recovered_walk_owners=recovered
