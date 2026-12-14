"""Authenticated task ownership for Make it mine; no production trip writes."""
import asyncio
import hashlib
import json
import threading
from fastapi import APIRouter,Request,HTTPException
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool
from pydantic import ValidationError
from research.lab_server import SCHEMAS,Command,Preference
from research.lab_service import Store
from research.mine_service import CardExposure,DiscoveryUI,MineLab,public_task as serialize_task
from research.lab_domain import active_stops
from research.mine_walk import usable_fix, sync_route_progress, geometry, project
from research.mine_verification import VERIFICATION_VERSION
from .http_api import APIContext
from .mine_classic import sync_classic
from .mine_settlement import finish_walk,recover_walk_records
from .shanghai_now_walk import check_theme,open_preview,restore_itinerary_photos
from .walking_models import Location

class MinePreference(Preference):
    enabled:bool=True

def mount_mine(app,lab=None):
    router=APIRouter(prefix='/api/mine');lock=threading.Lock();app.state.mine=lab
    def public_task(state, debug=False):
        result = serialize_task(state, debug=debug)
        if result.get("published_walk"):
            restore_itinerary_photos(getattr(app.state.business, "shanghai_now", None), result)
        return result

    def storage_path():
        db=getattr(app.state.business,'database',None)
        return db.path.with_name('make_it_mine.sqlite3') if db else None

    def service():
        with lock:
            if app.state.mine is None:
                path=storage_path()
                app.state.mine=MineLab(store=Store(path) if path else None);app.state.mine_owned=True
            catalogue=getattr(app.state.business,'shanghai_now',None)
            if catalogue:
                app.state.mine.published_walk_check=lambda *args,**kwargs:check_theme(catalogue,*args,**kwargs)
            return app.state.mine
    def recover_history(session):
        # An injected test application never opens the user's default lab DB.
        # The real server can migrate its existing local ended tasks on boot.
        if not app.state.business.accounts:return
        if app.state.mine is None:
            if not getattr(app.state,'mine_bootstrap_recovery',False) or not (session.get('trip_id') or session.get('mine_task')):return
            # Probe only the owner's old records before opening a lab service.
            # A fresh account/test database must not initialize unrelated tasks.
            import sqlite3
            path=storage_path()
            if path is None or not path.is_file():return
            from contextlib import closing
            with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as c:
                if not c.execute('SELECT 1 FROM mine_owners WHERE owner=? LIMIT 1',(session['owner'],)).fetchone():return
        recover_walk_records(service(),app.state.business,session)
    app.state.recover_mine_history=recover_history
    def identity(request):
        ctx=APIContext(request);token,session=ctx.session()
        owner=session.get('owner') or hashlib.sha256(token.encode()).hexdigest()
        return ctx,token,owner
    async def body(request):
        if request.headers.get('content-type','').split(';')[0]!='application/json':raise HTTPException(415,'json_required')
        chunks=bytearray()
        async for chunk in request.stream():
            chunks.extend(chunk)
            if len(chunks)>20000000:raise HTTPException(413,'import_too_large')
        try:
            data=json.loads(chunks)
            if not isinstance(data,dict):raise ValueError()
            return data
        except ValueError:raise HTTPException(400,'invalid_input')
    @router.get('/tasks')
    def recent(request:Request):
        ctx,token,owner=identity(request);return ctx.send(200,{'tasks':service().owned_recent(owner)},cookie=token)
    @router.post('/tasks')
    async def new(request:Request):
        data=await body(request)
        if data:raise HTTPException(400,'invalid_input')
        ctx,token,owner=identity(request);return ctx.send(200,public_task(service().owned_new(owner)),cookie=token)
    @router.post('/classic')
    async def classic(request:Request):
        data=await body(request);ctx,token,owner=identity(request)
        _,session=ctx.session();trip=ctx.app.request_read(session,ctx.app.current_trip)
        if not trip or trip['trip_id']!=data.get('trip_id') or trip['status'] not in ('PLANNED','ACTIVE'):
            raise HTTPException(409,'inactive_walk')
        try:result=await run_in_threadpool(sync_classic,service(),owner,trip)
        except ValueError as exc:raise HTTPException(409,str(exc))
        return ctx.send(200,public_task(result),cookie=token)

    @router.post('/shanghai-now/{walk_id}')
    async def published_walk(walk_id:str,request:Request):
        if await body(request):raise HTTPException(400,'invalid_input')
        ctx,token,owner=identity(request)
        if not ctx.app.shanghai_now:raise HTTPException(404,'not_found')
        try:
            result=await run_in_threadpool(open_preview,service(),owner,ctx.app.shanghai_now,walk_id)
        except KeyError as exc:raise HTTPException(404,'not_found') from exc
        except ValueError as exc:raise HTTPException(409,str(exc)) from exc
        return ctx.send(200,public_task(result),cookie=token)

    @router.get('/tasks/{tid}')
    def get(tid:str,request:Request):
        ctx,token,owner=identity(request);svc=service()
        try:svc.check_owner(owner,tid)
        except KeyError:raise HTTPException(404,'not_found')
        debug=request.query_params.get('debug')=='1'
        stored=svc.reconcile_simulation(tid) if not debug else svc.store.get(tid)
        if (not debug and stored.get('mode')=='make_it_mine' and stored.get('mine_status')=='review' and stored['original']
                and stored.get('automatic_verification_version',0)<VERIFICATION_VERSION
                and ((stored.get('job') or {}).get('action') != 'verify'
                     or stored['job'].get('status') == 'done')):
            try:stored=svc.submit(tid,stored['revision'],'verify',{})
            except ValueError:stored=svc.store.get(tid)
        result=public_task(stored,debug=debug)
        if result.get('recommendations'):
            result.update(svc.exposure_data(stored))
            # Legacy clients still understand the first member's counter.
            result['visible_card_ms']=svc.exposure_ms(tid,result['recommendations'][0]['node_id'])
        if debug:
            with service().store.db() as conn:
                result['card_exposure_ms']=dict(conn.execute('SELECT node_id,milliseconds FROM mine_card_exposure WHERE task_id=?',(tid,)))
                result['bundle_exposure_ms']=dict(conn.execute('SELECT bundle_id,milliseconds FROM mine_bundle_exposure WHERE task_id=?',(tid,)))
        _,session=ctx.session()
        result['current_mine_task']=session.get('mine_task')
        if result.get('classic_trip_id'):result['current_classic_trip']=session.get('trip_id')
        return ctx.send(200,result,cookie=token)

    @router.get('/tasks/{tid}/weather')
    def weather(tid:str,request:Request):
        ctx,token,owner=identity(request);svc=service()
        try:
            svc.check_owner(owner,tid)
            s=svc.store.get(tid)
        except KeyError:raise HTTPException(404,'not_found')
        stops=active_stops(s)
        loc=s['position']['location'] if usable_fix(s) and not s.get('simulation_of') else None
        if loc is None and stops:loc=s['nodes'][stops[0]['node_id']]['spatial'].get('entry')
        weather=ctx.app.world.get_current_weather(Location(**loc) if loc else None)
        return ctx.send(200,weather.to_dict(),cookie=token)

    @router.post('/tasks/{tid}/favorite')
    async def favorite(tid:str,request:Request):
        ctx,token,owner=identity(request);svc=service();data=await body(request)
        if set(data)!={'saved'} or type(data['saved']) is not bool:raise HTTPException(400,'invalid_input')
        try:
            svc.check_owner(owner,tid)
            s=svc.store.get(tid)
            if s.get('classic_trip_id') or s.get('simulation_of') or not active_stops(s):raise KeyError('not_found')
        except KeyError:raise HTTPException(404,'not_found')
        _,session=ctx.session()
        if not ctx.app.accounts:raise HTTPException(503,'account_unavailable')
        with ctx.app.database.transaction():
            ctx.app.accounts.sync(session)
            ctx.app.accounts.set_favorite(session,'mine',tid,data['saved'])
        return ctx.send(200,{'saved':data['saved']},cookie=token)
    @router.post('/tasks/{tid}/activate')
    async def activate(tid:str,request:Request):
        ctx,token,owner=identity(request);svc=service()
        try:svc.check_owner(owner,tid)
        except KeyError:raise HTTPException(404,'not_found')
        s=svc.store.get(tid);data=await body(request)
        if s.get('classic_trip_id') or s.get('simulation_of') or s['mine_status'] not in ('ready','walking'):
            raise HTTPException(409,'route_not_ready')
        _,session=ctx.session()
        def claim():
            if session.get('mine_task')==tid:
                if ctx.app.accounts:ctx.app.accounts.resume_current(session)
                else:session.pop('settlement',None)
                return
            if session.get('trip_id')!=data.get('classic') or session.get('mine_task')!=data.get('mine'):
                raise ValueError('stale_state_conflict')
            if s.get('published_walk') and svc.published_walk_check:
                version=next((v for v in s['versions'] if v['id']==s['active_version']),None)
                if not version:raise ValueError('route_not_ready')
                svc.published_walk_check(s,version['stops'],version['validation'])
            current=ctx.app.current_trip(session)
            if current and current['status']=='ACTIVE':
                ctx.app.trips.abandon_trip(current['trip_id'],expected_revision=current['state_revision'])
            if ctx.app.accounts:
                ctx.app.database.conn.execute('UPDATE people SET current_trip=NULL,mine_task=?,settlement_id=NULL WHERE id=?',(tid,owner))
            session.update(trip_id=None,mine_task=tid,pending=None,settlement_id=None)
            session.pop('settlement',None)
        try:ctx.app.request(session,claim)
        except ValueError:raise HTTPException(409,'stale_state_conflict')
        return ctx.send(200,{'active':tid},cookie=token)

    @router.get('/history')
    def mine_history(request:Request):
        ctx,token,owner=identity(request);svc=service()
        _,session=ctx.session()
        if ctx.app.accounts:
            recover_walk_records(svc,ctx.app,session)
            walks=ctx.app.request(session,lambda:ctx.app.accounts.extra_walk_history(session))
        else:
            from .walk_records import task_record,summary
            with svc.store.db() as c:
                rows=c.execute('''SELECT t.data FROM lab_tasks t JOIN mine_owners o ON o.task_id=t.id
                    WHERE o.owner=? AND json_extract(t.data,'$.mine_status')='ended' AND
                    (json_extract(t.data,'$.simulation_of') IS NOT NULL OR json_extract(t.data,'$.classic_trip_id') IS NULL)
                    ORDER BY t.updated DESC LIMIT 200''',(owner,)).fetchall()
            walks=[summary(task_record(json.loads(r[0]))) for r in rows]
        saved=[]
        if ctx.app.accounts:
            with ctx.app.database.lock:
                ids=[r[0] for r in ctx.app.database.conn.execute("SELECT target FROM favorites WHERE owner=? AND kind='mine' ORDER BY created DESC LIMIT 200",(owner,))]
            for tid in ids:
                try:
                    svc.check_owner(owner,tid)
                    route=svc.store.get(tid)
                except KeyError:
                    continue
                saved.append({'id':tid,'stops':[route['nodes'][x['node_id']]['name'] for x in active_stops(route)]})
        return ctx.send(200,{'walks':walks,'favorites':saved},cookie=token)

    @router.get('/tasks/{tid}/chat-stream/{request_id}')
    async def chat_stream(tid:str,request_id:str,request:Request):
        _,_,owner=identity(request);svc=service()
        try:svc.check_owner(owner,tid)
        except KeyError:raise HTTPException(404,'not_found')
        if svc.chat_updates(tid,request_id,0) is None:raise HTTPException(404,'not_found')
        async def events():
            offset=0
            idle=0
            while (updates:=svc.chat_updates(tid,request_id,offset)) is not None:
                for event,value in updates:
                    yield f'event: {event}\ndata: {json.dumps(value,ensure_ascii=False)}\n\n'
                    if event=='done':return
                offset+=len(updates)
                idle=0 if updates else idle+1
                if idle%50==0:yield ': keepalive\n\n'
                await asyncio.sleep(.2)
        return StreamingResponse(events(),media_type='text/event-stream',
                                 headers={'Cache-Control':'no-store','X-Accel-Buffering':'no'})

    @router.post('/tasks/{tid}/exposure')
    async def exposure(tid:str,request:Request):
        ctx,token,owner=identity(request);svc=service()
        try:
            svc.check_owner(owner,tid)
            item=CardExposure.model_validate(await body(request))
            await run_in_threadpool(svc.record_exposure,tid,item)
        except KeyError:raise HTTPException(404,'not_found')
        except ValidationError:raise HTTPException(400,'invalid_input')
        return ctx.send(200,{'saved':True},cookie=token)

    @router.post('/tasks/{tid}/discovery-ui')
    async def discovery_ui(tid:str,request:Request):
        ctx,token,owner=identity(request);svc=service()
        try:
            svc.check_owner(owner,tid)
            item=DiscoveryUI.model_validate(await body(request))
            await run_in_threadpool(svc.set_ui_paused,tid,item.paused)
        except KeyError:raise HTTPException(404,'not_found')
        except ValidationError:raise HTTPException(400,'invalid_input')
        return ctx.send(200,{'saved':True},cookie=token)

    @router.post('/tasks/{tid}/{action}')
    async def command(tid:str,action:str,request:Request):
        ctx,token,owner=identity(request);svc=service()
        try:svc.check_owner(owner,tid)
        except KeyError:raise HTTPException(404,'not_found')
        schemas={k:v for k,v in SCHEMAS.items() if k in ('import','select_point','segment','review_ocr','improve','confirm','search_node','propose','position','state','discover','feedback','undo')}
        schemas.update(verify=Command,preferences=MinePreference)
        schemas.update(getattr(svc,'schemas',{}))
        if action not in schemas:raise HTTPException(404,'not_found')
        try:
            data=schemas[action].model_validate(await body(request)).model_dump();revision=data.pop('revision')
            s=svc.store.get(tid)
            if action=='end':
                _,session=ctx.session()
                result=await run_in_threadpool(finish_walk,svc,ctx.app,session,owner,tid,revision)
                return ctx.send(200,{**public_task(result),'current_mine_task':session.get('mine_task'),
                    'current_classic_trip':session.get('trip_id')},cookie=token)
            if s.get('classic_trip_id'):
                _,session=ctx.session();trip=ctx.app.request_read(session,ctx.app.current_trip)
                if not trip or trip['trip_id']!=s['classic_trip_id'] or trip['status'] not in ('ACTIVE','PLANNED'):
                    raise ValueError('inactive_walk')
                if not s.get('simulation_of') and trip['state_revision']!=s['classic_revision']:
                    raise ValueError('stale_task_revision')
                if not s.get('simulation_of') and action=='confirm':
                    result=await run_in_threadpool(confirm_classic,svc,ctx,session,s,revision,data['proposal_id'])
                    return ctx.send(200,public_task(result),cookie=token)
                if not s.get('simulation_of') and action=='position' and trip['status']=='ACTIVE':
                    def commit_gps(dispositions):
                        return ctx.app.request_route(session,'commit_mine_gps',{'revision':s['classic_revision'],'dispositions':dispositions},
                                                     expected_trip_id=s['classic_trip_id'])
                    data['_commit_gps']=commit_gps
                if not s.get('simulation_of') and action in ('start','undo','verify','import','select_point','segment','review_ocr'):
                    raise ValueError('classic_trip_action_required')
            if action=='simulation':
                if s['revision']!=revision or tid in svc.busy:raise ValueError('stale_task_revision')
                result=await run_in_threadpool(svc.fork_simulation,s,owner,data['operation'])
                return ctx.send(200,public_task(result),cookie=token)
            if action in ('prepare_walk','discard_preview') or (action=='preferences' and not data.get('text') and s['mine_status']!='walking'):
                # These commands only persist local preview/discovery state. No
                # model/map job is necessary, and the next click sees the same revision.
                result=await run_in_threadpool(preview_state_edit,svc,tid,revision,action,data)
                return ctx.send(200,public_task(result),cookie=token)
            if action in ('start','end','access_fix','start_search','start_place','discover','branch','position','chat','state','return','cancel_branch','arrive_node','complete_node') and not s.get('classic_trip_id') and not s.get('simulation_of') and (action in ('start','end','access_fix','start_search','start_place') or s.get('mine_status')=='walking'):
                _,session=ctx.session()
                if session.get('mine_task')!=tid:raise ValueError('inactive_walk')
            result=svc.submit(tid,revision,action,data)
            return ctx.send(200,public_task(result),cookie=token)
        except ValidationError:raise HTTPException(400,'invalid_input')
        except ValueError as exc:raise HTTPException(409,str(exc))
    app.include_router(router)


def preview_state_edit(svc,tid,revision,action,data):
    with svc.lock:
        current=svc.store.get(tid)
        if tid in svc.busy or current['revision']!=revision:
            raise ValueError('stale_task_revision')
        svc.dispatch(current,action,data)
        current['job']=None
        svc.store.save(current,revision)
        return current


def confirm_classic(svc,ctx,session,s,revision,proposal_id):
    tid=s['id']
    with svc.lock:
        if tid in svc.busy or s['revision']!=revision or svc.store.get(tid)['revision']!=revision:
            raise ValueError('stale_task_revision')
        svc.busy.add(tid)
    try:
        version=svc.validator.confirm(s,proposal_id)
        snapshot=ctx.app.request_route(session,'commit_mine_assistant',
            {'task':s,'version':version,'revision':s['classic_revision']},expected_trip_id=s['classic_trip_id'])
        version['classic_version']=snapshot['route_versions'][-1]['version_id']
        s.update(classic_revision=snapshot['state_revision'],current_node=next((x['node_id'] for x in version['stops'] if x['node_id'] not in s['progress']),None),
                 assistant_proposal=None,job=None,spine_progress_m=0.,motion={},last_discovery=None)
        s.pop('projection',None)
        s.pop('route_fix',None);s.pop('segment_progress',None);s.pop('arrival_confirmation',None)
        sync_route_progress(s)
        if usable_fix(s):
            s['projection']=project(s['position']['location'],geometry(s)[0])
            if s['projection'] and s['projection']['gap']<=60:s['spine_progress_m']=s['projection']['along']
        svc.discovery.reset_route(s)
        svc.store.save(s,revision)
        return s
    finally:
        with svc.lock:svc.busy.discard(tid)
