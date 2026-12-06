"""Local-only research HTTP surface, separate from the production app."""
import json
import subprocess
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field, field_validator
from .agent import Runner, Store
from .providers import ROOT, PLATFORMS, valid_source


class RunInput(BaseModel):
    prompt:str=Field(min_length=5,max_length=1500)
    minutes:int=Field(default=240,ge=30,le=480)
    date:str|None=None
    source_urls:list[str]=Field(default_factory=list,max_length=4)

    @field_validator('date')
    @classmethod
    def date_value(cls,value):
        if value:
            from datetime import date
            date.fromisoformat(value)
        return value or None

    @field_validator('source_urls')
    @classmethod
    def source_values(cls,values):
        if any(not any(valid_source(u,p) for p in PLATFORMS) for u in values):raise ValueError('只支持小红书或抖音的完整帖子链接，不接受短链接')
        return values


class ResumeInput(BaseModel):
    mode:Literal['login','refine']='login'


def public_run(run):
    state=run['state']
    visible={k:v for k,v in state.items() if k not in ('messages','places','legs')}
    visible['sources']={k:{**s,'content':s['content'][:500]} for k,s in state['sources'].items()}
    return {**run,'state':visible}


def create_research_app(store=None,runner=None):
    store=store or Store(ROOT/'data/private/research/runs.sqlite3')
    runner=runner or Runner(store)
    app=FastAPI(title='TraceMate Research',docs_url=None,redoc_url=None,openapi_url=None)
    app.state.runner=runner;app.state.store=store
    logins={}

    @app.middleware('http')
    async def local_only(request:Request,call_next):
        host=request.url.hostname
        origin=request.headers.get('origin')
        if host not in ('127.0.0.1','localhost') or (request.client and request.client.host not in ('127.0.0.1','::1','testclient')):
            return JSONResponse({'error':'local_only'},status_code=403)
        if origin and urlsplit(origin).netloc!=request.headers.get('host'):
            return JSONResponse({'error':'invalid_origin'},status_code=403)
        if request.method=='POST':
            if request.headers.get('content-type','').split(';')[0]!='application/json':return JSONResponse({'error':'json_required'},status_code=415)
            # Small bounded read before FastAPI validation, including chunked bodies.
            body=bytearray()
            async for chunk in request.stream():
                body.extend(chunk)
                if len(body)>16000:return JSONResponse({'error':'body_too_large'},status_code=413)
            request._body=bytes(body)
        response=await call_next(request)
        response.headers['Cache-Control']='no-store'
        response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'"
        response.headers['X-Content-Type-Options']='nosniff'
        return response

    @app.get('/')
    def home():return FileResponse(ROOT/'research/ui/index.html')
    @app.get('/app.js')
    def js():return FileResponse(ROOT/'research/ui/app.js',media_type='text/javascript')
    @app.get('/style.css')
    def css():return FileResponse(ROOT/'research/ui/style.css',media_type='text/css')
    @app.get('/api/runs')
    def recent():return {'runs':store.recent(),'active':runner.active,'login_open':any(p.poll() is None for p in logins.values())}
    @app.post('/api/runs')
    def start(body:RunInput):
        if any(p.poll() is None for p in logins.values()):raise HTTPException(409,'先关闭登录浏览器再开始研究')
        try:return {'id':runner.start(body.model_dump())}
        except ValueError as exc:raise HTTPException(409,str(exc))
    @app.get('/api/runs/{rid}')
    def get(rid:str):
        try:return public_run(store.get(rid))
        except KeyError:raise HTTPException(404,'run_not_found')
    @app.post('/api/runs/{rid}/cancel')
    def cancel(rid:str):runner.cancel(rid);return {'status':'cancellation_requested'}
    @app.post('/api/runs/{rid}/resume')
    def resume(rid:str,body:ResumeInput):
        if any(p.poll() is None for p in logins.values()):raise HTTPException(409,'先关闭登录浏览器再继续研究')
        try:return {'id':runner.start(resume=rid,resume_mode=body.mode)}
        except KeyError:raise HTTPException(404,'run_not_found')
        except ValueError as exc:raise HTTPException(409,str(exc))
    @app.post('/api/login/{platform}')
    def login(platform:str):
        if platform not in PLATFORMS:raise HTTPException(400,'invalid_platform')
        if runner.active:raise HTTPException(409,'请等待任务暂停或先取消任务')
        if any(p.poll() is None for p in logins.values()):raise HTTPException(409,'已有登录窗口，请先关闭')
        target=ROOT/'data/private/research';target.mkdir(parents=True,exist_ok=True)
        with (target/'login.log').open('ab') as log:
            p=subprocess.Popen(['node',str(ROOT/'research/browser.cjs')],cwd=ROOT/'research',stdin=subprocess.PIPE,stdout=log,stderr=log)
            p.stdin.write(json.dumps({'platform':platform,'action':'login'}).encode());p.stdin.close()
        logins[platform]=p
        return {'status':'login_opened','message':'请在电脑上弹出的独立浏览器完成登录/验证，关闭该窗口后点继续。'}
    return app
