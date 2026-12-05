"""Run TraceMate on FastAPI/Uvicorn: python web_server.py --port 8765 [--offline]."""
import argparse
import json
import os
from pathlib import Path
from src.fastapi_app import create_app
from src.asgi_server import ASGIServer
from src.web_sdk import load_local_environment

PUBLIC=Path(__file__).resolve().parent/'frontend'
# Compatibility names for local scripts; these now create/run ASGI applications.
handler_for=create_app
ExclusiveHTTPServer=ASGIServer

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
    server=ASGIServer((args.host,args.port),create_app(db_path=os.environ.get('TRACEMATE_DB_PATH') or str(private/'tracemate.sqlite3')))
    print(f'TraceMate: http://{args.host}:{args.port}',flush=True)
    try:server.serve_forever()
    finally:server.server_close()
