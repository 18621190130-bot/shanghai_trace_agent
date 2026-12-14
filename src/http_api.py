"""Synchronous API adapter. Each complete business operation stays on one worker thread."""
from dataclasses import asdict
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import urlsplit, parse_qs, unquote
import ipaddress
import json
import logging
import mimetypes
import os
import traceback
from starlette.responses import Response
from .intent_parser import IntentParseError
from .providers.base import ExternalProviderError
from .llm_client import LLMClientError
from .account_store import AccountError
from .web_sdk import proxy_sdk

PUBLIC=Path(__file__).resolve().parents[1]/'frontend'
WALK_PHOTO_SOURCES = ("https://sghimages.shobserver.cn https://imgpai.thepaper.cn "
                      "https://obj.shine.cn https://westbundmuseum-storage.event-lightning.com https://img1.xinmin.cn "
                      "https://ep.shxwcb.com https://upload.wikimedia.org")
CSP=("default-src 'self'; script-src 'self' https://webapi.amap.com https://*.amap.com 'unsafe-eval'; worker-src 'self' blob:; "
     "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https://*.amap.com https://*.autonavi.com " + WALK_PHOTO_SOURCES +
     "; connect-src 'self' https://*.amap.com https://*.autonavi.com; font-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'")

class APIContext:
    def __init__(self, request):
        self.request=request
        self.app=request.app.state.business
        self.maps=request.app.state.maps
        self.headers=request.headers
        self.path=request.url.path + ('?'+request.url.query if request.url.query else '')
        self.port=request.scope.get('server', ('localhost',8765))[1]
        self.client_address=(request.client.host if request.client else 'local',0)

    def send(self,status,body,mime='application/json; charset=utf-8',cookie=None):
        if not isinstance(body,bytes):body=json.dumps(body,ensure_ascii=False,allow_nan=False).encode()
        response=Response(body,status_code=status,headers={'Content-Type':mime,
            'Cache-Control':'no-store' if mime.startswith('application/json') else 'private, max-age=60'})
        if cookie:
            secure='; Secure' if self.is_public_request() else ''
            response.headers['Set-Cookie']=f'tm_session={cookie}; HttpOnly; SameSite=Strict; Path=/; Max-Age=7776000'+secure
        return response

    def session(self):
        cookies=SimpleCookie();cookies.load(self.headers.get('Cookie',''))
        return self.app.session(cookies['tm_session'].value if 'tm_session' in cookies else None)

    def public_host(self):
        configured=os.environ.get('TRACEMATE_PUBLIC_HOST_FILE')
        if configured:
            try:return Path(configured).read_text(encoding='utf-8').strip().lower()
            except OSError:return ''
        return (os.environ.get('TRACEMATE_PUBLIC_HOST') or os.environ.get('RENDER_EXTERNAL_HOSTNAME','')).strip().lower()

    def public_hosts(self):
        return {host for host in (self.public_host(),os.environ.get('RENDER_EXTERNAL_HOSTNAME','').strip().lower()) if host}

    def is_public_request(self):
        return self.headers.get('Host','').lower() in self.public_hosts()

    def client_ip(self):
        value=self.client_address[0]
        if self.is_public_request():
            # Both the preview tunnel and Render's public edge use Cloudflare.
            # Do not trust a client-supplied X-Forwarded-For chain.
            value=self.headers.get('CF-Connecting-IP',value)
        try:return str(ipaddress.ip_address(value))
        except ValueError:return self.client_address[0]

    def valid_host(self):
        allowed={f'127.0.0.1:{self.port}',f'localhost:{self.port}'}
        allowed.update(self.public_hosts())
        return self.headers.get('Host','').lower() in allowed

    def get(self):
        if not self.valid_host():return self.send(403,{'error':'invalid_host'})
        url=urlsplit(self.path)
        try:
            if url.path=='/healthz':
                if self.app.accounts:
                    if not self.app.database.lock.acquire(timeout=1):return self.send(503,{'status':'busy'})
                    try:self.app.database.conn.execute('SELECT 1').fetchone()
                    finally:self.app.database.lock.release()
                return self.send(200,{'status':'ok'})
            if url.path.startswith('/_AMapService/'):
                body,mime=proxy_sdk(url.path.removeprefix('/_AMapService'),url.query);return self.send(200,body,mime)
            if url.path=='/api/poi-images':
                path=PUBLIC.parent/'data/poi_images.json'
                return self.send(200,json.loads(path.read_text(encoding='utf-8')))
            if url.path.startswith('/image-review/'):
                if self.is_public_request():
                    return self.send(404,{'error':'not_found'})
                name=url.path.removeprefix('/image-review/') or 'image_audit.html'
                if name not in {'image_audit.html','image_audit.json','review_template.json','review.js','review.css'}:return self.send(404,{'error':'not_found'})
                path=PUBLIC.parent/'examples/poi_images'/name
                mime='text/javascript' if name.endswith('.js') else mimetypes.guess_type(name)[0] or 'application/json'
                return self.send(200,path.read_bytes(),mime+'; charset=utf-8')
            if url.path=='/api/bootstrap':
                token,session=self.session()
                recover=getattr(self.request.app.state,'recover_mine_history',None)
                if recover:recover(session)
                return self.send(200,self.app.request(session,lambda:self.app.bootstrap(session)),cookie=token)
            if url.path=='/api/curated':
                return self.send(200,{'walks':self.app.curated.catalogue()})
            if url.path=='/api/shanghai-now':
                catalogue=self.app.shanghai_now
                now=catalogue.clock() if catalogue else None
                return self.send(200,{'walks':catalogue.catalogue(now=now) if catalogue else [],
                                      'as_of':now.isoformat() if now else None})
            if url.path=='/api/map':
                query={k:v[0] for k,v in parse_qs(url.query).items()}
                body,mime=self.maps.get(query);return self.send(200,body,mime)
            if url.path.startswith('/api/'):return self.send(404,{'error':'not_found'})
            relative=unquote(url.path).lstrip('/') or 'index.html'
            path=(PUBLIC/relative).resolve()
            if not path.is_relative_to(PUBLIC.resolve()) or not path.is_file():
                return self.send(404,{'error':'not_found'})
            if ((path.parent == PUBLIC/'assets'/'hero' and path.name.endswith('.v1.webp'))
                    or (path.parent == PUBLIC/'assets'/'atlas' and path.suffix == '.webp')):
                return Response(path.read_bytes(), media_type='image/webp',
                                headers={'Cache-Control':'public, max-age=31536000, immutable'})
            mime='text/javascript' if path.suffix=='.js' else mimetypes.guess_type(path)[0] or 'application/octet-stream'
            return self.send(200,path.read_bytes(),mime+'; charset=utf-8' if mime.startswith(('text/','application/json')) else mime)
        except ExternalProviderError:return self.send(503,{'error':'provider_unavailable'})
        except ValueError:return self.send(400,{'error':'invalid_input'})
        except Exception:return self.send(500,{'error':'server_error'})

    def post(self, body):
        if not self.valid_host():return self.send(403,{'error':'invalid_host'})
        try:
            origin=self.headers.get('Origin')
            if origin and urlsplit(origin).netloc!=self.headers.get('Host'):return self.send(403,{'error':'invalid_origin'})
            token,session=self.session()
            guarded=self.path in ('/api/generate','/api/clarify','/api/trip/action','/api/trip/turn','/api/guidance/direction')
            if self.app.accounts and guarded and 'expected_current_trip_id' not in body:raise ValueError('stale_state_conflict')
            expected_trip=body.pop('expected_current_trip_id',...)
            if self.path.startswith('/api/account/'):
                ip=self.client_ip()
                result=self.app.account_action(session,self.path.removeprefix('/api/account/'),body,ip)
                return self.send(200,result,cookie=result.pop('_cookie',token))
            mutations={'/api/generate':'generate','/api/clarify':'clarify','/api/trip/action':'action',
                       '/api/trip/turn':'turn','/api/guidance/direction':'guidance_direction'}
            if self.path in mutations:
                result=self.app.request_route(session,mutations[self.path],body,expected_trip_id=expected_trip)
                return self.send(200,result,cookie=token)
            routes={'/api/arrival/context':lambda s:self.app.arrivals.context(s),
                    '/api/guidance/route':lambda s:self.app.guidance.route(body),
                    '/api/guidance/search':lambda s:self.app.guidance.search(body),
                    '/api/guidance/describe':lambda s:self.app.guidance.describe(body),
                    '/api/guidance/location':lambda s:dict(location=asdict(self.app.guidance.location(body.get('location')))),
                    '/api/arrival/check':lambda s:self.app.arrivals.check(s,body),
                    '/api/arrival/content':lambda s:self.app.arrivals.content(body.get('poi_id')),
                    '/api/reality':lambda s:self.app.reality(s,body),
                    '/api/nearby':lambda s:self.app.nearby(body),
                    '/api/poi':lambda s:self.app.world.get_poi_live_info(body.get('poi_id')).to_dict()}
            if self.path not in routes:return self.send(404,{'error':'not_found'})
            return self.send(200,self.app.request_read(session,routes[self.path]),cookie=token)
        except AccountError as exc:
            code=str(exc)
            return self.send(503 if code in ('mail_unavailable','account_unavailable') else 429 if code=='code_rate_limited' else 404 if code=='not_found' else 400,{'error':code})
        except IntentParseError:
            logging.warning('api_failure path=%s type=IntentParseError',self.path)
            return self.send(502,{'error':'language_parse_error'})
        except LLMClientError:return self.send(503,{'error':'language_provider_unavailable'})
        except ExternalProviderError:return self.send(503,{'error':'provider_unavailable'})
        except (ValueError,KeyError,TypeError) as exc:
            # Record only code locations and exception type, never body, cookies or keys.
            logging.warning('api_failure path=%s type=%s frames=%s', self.path,type(exc).__name__,
                [(Path(f.filename).name,f.lineno,f.name) for f in traceback.extract_tb(exc.__traceback__)])
            known={'stale_state_conflict','no_trip','active_trip_requires_replan','natural_language_unavailable','no_pending_question','zone_mismatch','direction_locked','location_outside'}
            code=str(exc) if str(exc) in known else 'invalid_input'
            return self.send(409 if code=='stale_state_conflict' else 400,{'error':code})
        except Exception:return self.send(500,{'error':'server_error'})
