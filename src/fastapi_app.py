"""FastAPI application factory; no database is opened merely by importing it."""
from contextlib import asynccontextmanager
import json
import os
from .shanghai_now_cron import Cron, mount_cron
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from pydantic import RootModel
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import JSONResponse
from .http_api import APIContext, CSP
from .web_app import WebApplication
from .web_map import StaticMapService


class APIBody(RootModel[dict]):
    """Existing request object; domain services retain field and mode validation."""


async def read_body(request: Request) -> APIBody:
    if request.headers.get('content-type','').split(';')[0].strip().lower()!='application/json':
        raise HTTPException(415, 'json_required')
    limit=196608 if request.url.path=='/api/account/profile' else 32768
    try:
        length=int(request.headers.get('content-length','0'))
    except ValueError:
        raise HTTPException(400,'invalid_input')
    if length>limit or length<0:
        raise HTTPException(413,'invalid_input')
    chunks=bytearray()
    async for chunk in request.stream():
        chunks.extend(chunk)
        if len(chunks)>limit:raise HTTPException(413,'invalid_input')
    if not chunks:raise HTTPException(413,'invalid_input')
    try:
        value=json.loads(chunks)
        if not isinstance(value,dict):raise ValueError()
        return APIBody(value)
    except (ValueError,UnicodeError):
        raise HTTPException(400,'invalid_input')


def create_app(business=None, map_service=None, *, db_path=None):
    owned=business is None

    @asynccontextmanager
    async def lifespan(app):
        if owned:app.state.business=await run_in_threadpool(lambda:WebApplication(db_path=db_path))
        if os.getenv("SHANGHAI_NOW_ENABLED") == "true" and app.state.business.shanghai_now:
            cron = Cron(app.state.business.shanghai_now)
            app.state.now_cron = cron
            cron.start("tick" if any(r["kind"] in ("weekly", "daily") for r in cron.schedule.status()) else "bootstrap")
        try:yield
        finally:
            if getattr(app.state,'mine_owned',False):
                await run_in_threadpool(app.state.mine.shutdown)
            if owned and app.state.business.accounts:
                await run_in_threadpool(app.state.business.database.conn.close)

    app=FastAPI(title='TraceMate API',version='1.0.0',lifespan=lifespan,
                docs_url=None,redoc_url=None,openapi_url=None,redirect_slashes=False)
    app.state.business=business
    app.state.maps=map_service or StaticMapService()
    app.state.mine_bootstrap_recovery=owned

    @app.middleware('http')
    async def transport_policy(request,call_next):
        context=APIContext(request)
        if not context.valid_host():response=JSONResponse({'error':'invalid_host'},status_code=403)
        elif request.method=='POST' and request.headers.get('origin') and not _same_origin(request):
            response=JSONResponse({'error':'invalid_origin'},status_code=403)
        else:
            try:response=await call_next(request)
            except Exception:response=JSONResponse({'error':'server_error'},status_code=500)
        response.headers['X-Content-Type-Options']='nosniff'
        response.headers['Referrer-Policy']='same-origin'
        response.headers['Content-Security-Policy']=CSP
        if 'cache-control' not in response.headers:response.headers['Cache-Control']='no-store'
        return response

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request,exc):
        code={404:'not_found',405:'method_not_allowed'}.get(exc.status_code,exc.detail)
        return JSONResponse({'error':code},status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request,exc):
        return JSONResponse({'error':'invalid_input'},status_code=400)

    def get_endpoint(request: Request):
        return APIContext(request).get()

    def post_endpoint(request: Request, body: APIBody=Depends(read_body)):
        return APIContext(request).post(body.root)

    router=APIRouter()
    for path in ['/healthz','/api/bootstrap','/api/curated','/api/shanghai-now','/api/map','/api/poi-images']:
        router.add_api_route(path,get_endpoint,methods=['GET'],name=path.strip('/').replace('/','_'))
    paths=['arrival/context','guidance/route','guidance/search','guidance/describe',
           'guidance/location','guidance/direction','arrival/check','arrival/content',
           'generate','clarify','trip/action','trip/turn','reality','nearby','poi']
    for path in paths:
        router.add_api_route('/api/'+path,post_endpoint,methods=['POST'],name=path.replace('/','_'),
            openapi_extra={'requestBody':{'required':True,'content':{'application/json':{'schema':APIBody.model_json_schema()}}}})
    router.add_api_route('/api/account/{action}',post_endpoint,methods=['POST'])
    app.include_router(router)

    @app.get('/api/shanghai-now/{walk_id}')
    def current_walk(walk_id: str, request: Request):
        context=APIContext(request)
        catalogue=context.app.shanghai_now
        try:
            if catalogue:
                return context.send(200,catalogue.detail(walk_id))
        except KeyError:
            pass
        raise HTTPException(404,'not_found')

    from .mine_api import mount_mine
    mount_mine(app)
    mount_cron(app)

    @app.get('/openapi.json',include_in_schema=False)
    def schema(request: Request):
        if APIContext(request).is_public_request():raise HTTPException(404,'not_found')
        return app.openapi()

    # Registered last so static assets never shadow API endpoints.
    app.add_api_route('/{path:path}',get_endpoint,methods=['GET'],include_in_schema=False)
    return app


def _same_origin(request):
    from urllib.parse import urlsplit
    return urlsplit(request.headers['origin']).netloc==request.headers.get('host')
