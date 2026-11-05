"""Run TraceMate locally: python web_server.py --port 8765 [--offline]."""
from dataclasses import asdict
import argparse
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
import ipaddress
import logging
import mimetypes
import os
import socket
import traceback
from pathlib import Path
from urllib.parse import urlsplit,parse_qs,unquote
from src.intent_parser import IntentParseError
from src.web_app import WebApplication
from src.web_map import StaticMapService
from src.web_sdk import load_local_environment, proxy_sdk
from src.providers.base import ExternalProviderError
from src.llm_client import LLMClientError
from src.account_store import AccountError

PUBLIC=Path(__file__).resolve().parent/'frontend'


class ExclusiveHTTPServer(ThreadingHTTPServer):
    """Never serve a new UI against another process sharing this port on Windows."""
    allow_reuse_address = False

    def server_bind(self):
        if os.name=='nt':
            self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        super().server_bind()


def handler_for(app,map_service=None):
    maps=map_service or StaticMapService()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass

        def send(self,status,body,mime='application/json; charset=utf-8',cookie=None):
            if not isinstance(body,bytes):body=json.dumps(body,ensure_ascii=False,allow_nan=False).encode()
            self.send_response(status)
            self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(body)))
            self.send_header('Cache-Control','no-store' if mime.startswith('application/json') else 'private, max-age=60')
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Referrer-Policy','same-origin')
            self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self' https://webapi.amap.com https://*.amap.com 'unsafe-eval'; worker-src 'self' blob:; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https://*.amap.com https://*.autonavi.com; connect-src 'self' https://*.amap.com https://*.autonavi.com; font-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'")
            if cookie:
                secure='; Secure' if self.is_public_request() else ''
                self.send_header('Set-Cookie',f'tm_session={cookie}; HttpOnly; SameSite=Strict; Path=/; Max-Age=7776000'+secure)
            self.end_headers()
            try:self.wfile.write(body)
            except (BrokenPipeError,ConnectionResetError):pass

        def session(self):
            cookies=SimpleCookie();cookies.load(self.headers.get('Cookie',''))
            return app.session(cookies['tm_session'].value if 'tm_session' in cookies else None)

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
            allowed={f'127.0.0.1:{self.server.server_port}',f'localhost:{self.server.server_port}'}
            allowed.update(self.public_hosts())
            return self.headers.get('Host','').lower() in allowed

        def do_GET(self):
            if not self.valid_host():return self.send(403,{'error':'invalid_host'})
            url=urlsplit(self.path)
            try:
                if url.path=='/healthz':
                    if app.accounts:
                        if not app.database.lock.acquire(timeout=1):return self.send(503,{'status':'busy'})
                        try:app.database.conn.execute('SELECT 1').fetchone()
                        finally:app.database.lock.release()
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
                    token,session=self.session();return self.send(200,app.request(session,lambda:app.bootstrap(session)),cookie=token)
                if url.path=='/api/curated':
                    return self.send(200,{'walks':app.curated.catalogue()})
                if url.path=='/api/map':
                    query={k:v[0] for k,v in parse_qs(url.query).items()}
                    body,mime=maps.get(query);return self.send(200,body,mime)
                if url.path.startswith('/api/'):return self.send(404,{'error':'not_found'})
                relative=unquote(url.path).lstrip('/') or 'index.html'
                path=(PUBLIC/relative).resolve()
                if not path.is_relative_to(PUBLIC.resolve()) or not path.is_file():
                    return self.send(404,{'error':'not_found'})
                mime='text/javascript' if path.suffix=='.js' else mimetypes.guess_type(path)[0] or 'application/octet-stream'
                return self.send(200,path.read_bytes(),mime+'; charset=utf-8' if mime.startswith(('text/','application/json')) else mime)
            except ExternalProviderError:return self.send(503,{'error':'provider_unavailable'})
            except ValueError:return self.send(400,{'error':'invalid_input'})
            except Exception:return self.send(500,{'error':'server_error'})

        def do_POST(self):
            if not self.valid_host():return self.send(403,{'error':'invalid_host'})
            try:
                origin=self.headers.get('Origin')
                if origin and urlsplit(origin).netloc!=self.headers.get('Host'):return self.send(403,{'error':'invalid_origin'})
                if self.headers.get_content_type()!='application/json':return self.send(415,{'error':'json_required'})
                length=int(self.headers.get('Content-Length','0'))
                limit=196608 if self.path=='/api/account/profile' else 32768
                if not 0<length<=limit:return self.send(413,{'error':'invalid_input'})
                body=json.loads(self.rfile.read(length))
                if not isinstance(body,dict):raise ValueError('invalid_input')
                token,session=self.session()
                guarded=self.path in ('/api/generate','/api/clarify','/api/trip/action','/api/trip/turn','/api/guidance/direction')
                if app.accounts and guarded and 'expected_current_trip_id' not in body:raise ValueError('stale_state_conflict')
                expected_trip=body.pop('expected_current_trip_id',...)
                if self.path.startswith('/api/account/'):
                    ip=self.client_ip()
                    result=app.account_action(session,self.path.removeprefix('/api/account/'),body,ip)
                    return self.send(200,result,cookie=result.pop('_cookie',token))
                routes={'/api/arrival/context':lambda:app.arrivals.context(session),
                        '/api/guidance/route':lambda:app.guidance.route(body),
                        '/api/guidance/search':lambda:app.guidance.search(body),
                        '/api/guidance/describe':lambda:app.guidance.describe(body),
                        '/api/guidance/location':lambda:dict(location=asdict(app.guidance.location(body.get('location')))),
                        '/api/guidance/direction':lambda:app.guidance_direction(session,body),
                        '/api/arrival/check':lambda:app.arrivals.check(session,body),
                        '/api/arrival/content':lambda:app.arrivals.content(body.get('poi_id')),
                        '/api/generate':lambda:app.generate(session,body),'/api/clarify':lambda:app.clarify(session,body),
                        '/api/trip/action':lambda:app.action(session,body),'/api/trip/turn':lambda:app.turn(session,body),'/api/reality':lambda:app.reality(session,body),
                        '/api/nearby':lambda:app.nearby(body),
                        '/api/poi':lambda:app.world.get_poi_live_info(body.get('poi_id')).to_dict()}
                if self.path not in routes:return self.send(404,{'error':'not_found'})
                return self.send(200,app.request(session,routes[self.path],expected_trip_id=expected_trip if guarded else ...),cookie=token)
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
    return Handler


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--port',type=int,default=int(os.environ.get('PORT','8765')));parser.add_argument('--offline',action='store_true')
    parser.add_argument('--demo',action='store_true',help='Enable clearly labeled simulated location controller')
    parser.add_argument('--host',default='0.0.0.0' if os.environ.get('RENDER')=='true' else '127.0.0.1')
    args=parser.parse_args()
    if os.environ.get('RENDER')=='true':
        db_path=Path(os.environ.get('TRACEMATE_DB_PATH',''))
        disk=Path('/var/data')
        if not disk.is_mount() or not db_path.is_absolute() or not db_path.resolve().is_relative_to(disk):
            parser.error('Render requires a persistent disk at /var/data and TRACEMATE_DB_PATH inside it.')
    os.environ['TRACEMATE_ENABLE_DEMO_MODE']='true' if args.demo else 'false'
    load_local_environment()
    if args.offline:
        os.environ['AMAP_WEB_SERVICE_KEY']='';os.environ['DEEPSEEK_API_KEY']='';os.environ['AMAP_JS_API_KEY']='';os.environ['AMAP_JS_SECURITY_CODE']=''
    elif not os.environ.get('AMAP_WEB_SERVICE_KEY') and os.environ.get('AMAP_API_KEY'):
        # Existing local configuration alias, process-only; never exported to the browser.
        os.environ['AMAP_WEB_SERVICE_KEY']=os.environ['AMAP_API_KEY']
    private=PUBLIC.parent/'data/private'
    mail_config=private/'mail.json'
    if mail_config.exists():
        for key,value in json.loads(mail_config.read_text(encoding='utf-8')).items():
            if key in ('HOST','PORT','FROM','USER','PASSWORD'):os.environ.setdefault('TRACEMATE_SMTP_'+key,str(value))
    server=ExclusiveHTTPServer((args.host,args.port),handler_for(WebApplication(db_path=os.environ.get('TRACEMATE_DB_PATH') or str(private/'tracemate.sqlite3'))))
    print(f'TraceMate: http://{args.host}:{args.port}',flush=True)
    try:server.serve_forever()
    except KeyboardInterrupt:server.server_close()
