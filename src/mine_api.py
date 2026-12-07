"""Authenticated task ownership for Make it mine; no production trip writes."""
import hashlib
import json
import threading
from fastapi import APIRouter,Request,HTTPException
from pydantic import ValidationError
from research.lab_server import SCHEMAS,Command,Preference
from research.mine_service import MineLab,public_task
from .http_api import APIContext

class MinePreference(Preference):
    enabled:bool=True

def mount_mine(app,lab=None):
    router=APIRouter(prefix='/api/mine');lock=threading.Lock();app.state.mine=lab
    def service():
        with lock:
            if app.state.mine is None:app.state.mine=MineLab();app.state.mine_owned=True
            return app.state.mine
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
    @router.get('/tasks/{tid}')
    def get(tid:str,request:Request):
        ctx,token,owner=identity(request)
        try:service().check_owner(owner,tid)
        except KeyError:raise HTTPException(404,'not_found')
        return ctx.send(200,public_task(service().store.get(tid),debug=request.query_params.get('debug')=='1'),cookie=token)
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
            if action=='simulation':
                s=svc.store.get(tid)
                if s['revision']!=revision or tid in svc.busy:raise ValueError('stale_task_revision')
                result=svc.fork_simulation(s,owner)
                return ctx.send(200,public_task(result),cookie=token)
            result=svc.submit(tid,revision,action,data)
            return ctx.send(200,public_task(result),cookie=token)
        except ValidationError:raise HTTPException(400,'invalid_input')
        except ValueError as exc:raise HTTPException(409,str(exc))
    app.include_router(router)
