"""Isolated import lab: strict HTTP commands, local by default, optional gated tunnel."""
import os
import re
import secrets
from datetime import date
from typing import Literal
from urllib.parse import urlsplit
from fastapi import FastAPI,Request,HTTPException
from fastapi.responses import FileResponse,JSONResponse
from pydantic import Field,ValidationError,field_validator
from .lab_domain import Strict,Operation
from .lab_service import Lab
from .providers import ROOT

Category=Literal['restaurant','snack','cafe','dessert','bookshop','craft','fashion','art','architecture','photography','nightlife']
class New(Strict):
    minutes:int=Field(default=240,ge=30,le=600)
    date:str|None=None
    @field_validator('date')
    @classmethod
    def check_date(cls,v):
        if v:date.fromisoformat(v)
        return v or None
class Command(Strict):
    revision:int=Field(ge=0)
class Import(Command):
    share:str=Field(default='',max_length=3000)
    text:str=Field(default='',max_length=30000)
    images:list[str]=Field(default_factory=list,max_length=9)
class Preference(Command):
    text:str=Field(default='',max_length=1500)
    include:list[Category]=Field(default_factory=list,max_length=11)
    exclude:list[Category]=Field(default_factory=list,max_length=11)
    adjacent:bool=True
    willing_detour:bool=False
class Search(Command):
    name:str=Field(min_length=1,max_length=100)
    kind:Literal['point','segment','area']='point'
class Select(Command):
    node_id:str
    poi_id:str
    entry_confirmed:bool=False
class Segment(Command):
    node_id:str
    start_id:str
    end_id:str
    via_ids:list[str]=Field(default_factory=list,max_length=8)
class Improve(Command):
    text:str=Field(min_length=1,max_length=1500)
class Propose(Command):
    operations:list[Operation]=Field(max_length=30)
class Confirm(Command):
    proposal_id:str
class Review(Command):
    text:str=Field(default='',max_length=30000)
class Coordinate(Strict):
    lat:float=Field(ge=-90,le=90,allow_inf_nan=False)
    lng:float=Field(ge=-180,le=180,allow_inf_nan=False)
    coordinate_system:Literal['GCJ02','WGS84']='GCJ02'
class Position(Command):
    location:Coordinate
    accuracy:float=Field(ge=0,le=100000,allow_inf_nan=False)
    mode:Literal['gps','simulation']
class State(Command):
    state:Literal['walking','eating','area_exploration','heading_to_discovery','segment']
    enabled:bool=True
class Complete(Command):
    node_id:str
class Discover(Command):
    manual:bool=True
    mode:Literal['hybrid','rules','distance','agent']='hybrid'
class Compare(Discover):
    cache_mode:Literal['warm','cold']='warm'
    suite:Literal['serendipity','all']='serendipity'
class Feedback(Command):
    node_id:str
    feedback:Literal['accept','reject','later']
class CompareFeedback(Command):
    comparison_id:str
    mode:Literal['hybrid','rules','distance','agent','legacy']
    relevance:int=Field(ge=1,le=5)
    novelty:int=Field(ge=1,le=5)
    accuracy:int=Field(ge=1,le=5)
    experience:int=Field(ge=1,le=5)
    note:str=Field(default='',max_length=500)
SCHEMAS={'import':Import,'preferences':Preference,'search_node':Search,'select_point':Select,'segment':Segment,
 'validate_original':Command,'improve':Improve,'propose':Propose,'confirm':Confirm,'review_ocr':Review,
 'position':Position,'state':State,'complete':Complete,'undo':Command,'discover':Discover,'compare':Compare,
 'feedback':Feedback,'comparison_feedback':CompareFeedback}

def create_research_app(lab=None):
    lab=lab or Lab();app=FastAPI(title='TraceMate Import Lab',docs_url=None,redoc_url=None,openapi_url=None)
    app.state.lab=lab
    public_host=os.getenv('TRACEMATE_LAB_PUBLIC_HOST','').strip().lower()
    access=os.getenv('TRACEMATE_LAB_ACCESS_TOKEN','')
    if public_host and len(access)<24:raise ValueError('public_lab_requires_access_token_at_least_24_chars')
    @app.middleware('http')
    async def protect(req:Request,next):
        local=req.url.hostname in ('localhost','127.0.0.1') and (not req.client or req.client.host in ('127.0.0.1','::1','testclient'))
        if not local and (not public_host or req.url.hostname!=public_host):return JSONResponse({'error':'local_only'},403)
        if req.headers.get('origin') and urlsplit(req.headers['origin']).netloc!=req.headers.get('host'):return JSONResponse({'error':'invalid_origin'},403)
        if not local and req.url.path not in ('/','/app.js','/style.css','/api/unlock'):
            if not secrets.compare_digest(req.cookies.get('lab_access',''),access):return JSONResponse({'error':'access_required'},401)
        if req.method=='POST':
            if req.headers.get('content-type','').split(';')[0]!='application/json':return JSONResponse({'error':'json_required'},415)
            body=bytearray()
            async for chunk in req.stream():
                body.extend(chunk)
                if len(body)>20000000:return JSONResponse({'error':'body_too_large'},413)
            req._body=bytes(body)
        res=await next(req)
        res.headers['Cache-Control']='no-store'
        res.headers['X-Content-Type-Options']='nosniff'
        res.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"
        return res
    @app.post('/api/unlock')
    async def unlock(req:Request):
        body=await req.json()
        if not access or not secrets.compare_digest(str(body.get('token','')),access):raise HTTPException(403,'invalid_access_token')
        res=JSONResponse({'ok':True});res.set_cookie('lab_access',access,httponly=True,secure=True,samesite='strict',max_age=86400);return res
    @app.get('/')
    def home():return FileResponse(ROOT/'research/lab_ui/index.html')
    @app.get('/app.js')
    def js():return FileResponse(ROOT/'research/lab_ui/app.js',media_type='text/javascript')
    @app.get('/style.css')
    def css():return FileResponse(ROOT/'research/lab_ui/style.css',media_type='text/css')
    @app.get('/api/tasks')
    def recent():return {'tasks':lab.store.recent(),'budget':lab.importer.usage()}
    @app.post('/api/tasks')
    def new(body:New):return lab.new(**body.model_dump())
    @app.get('/api/tasks/{tid}')
    def get(tid:str):
        try:return lab.store.get(tid)
        except KeyError:raise HTTPException(404,'task_not_found')
    @app.post('/api/tasks/{tid}/{action}')
    async def command(tid:str,action:str,req:Request):
        if action not in SCHEMAS:raise HTTPException(404,'unknown_action')
        try:
            body=SCHEMAS[action].model_validate(await req.json()).model_dump();revision=body.pop('revision')
            return lab.submit(tid,revision,action,body)
        except ValidationError:raise HTTPException(422,'invalid_command_fields')
        except KeyError:raise HTTPException(404,'task_not_found')
        except ValueError as exc:raise HTTPException(409,str(exc))
    @app.get('/images/{key}.png')
    def image(key:str):
        if not re.fullmatch('[a-f0-9]{64}',key):raise HTTPException(404)
        p=lab.importer.root/(key+'.png')
        if not p.is_file():raise HTTPException(404)
        return FileResponse(p)
    return app
