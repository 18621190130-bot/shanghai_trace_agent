"""python research_server.py [--port 8877]; local-only single-agent experiment."""
import argparse
import os
from src.asgi_server import ASGIServer
from research.lab_server import create_research_app

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port',type=int,default=8877)
    args=parser.parse_args()
    if not os.environ.get('AMAP_WEB_SERVICE_KEY') and os.environ.get('AMAP_API_KEY'):
        os.environ['AMAP_WEB_SERVICE_KEY']=os.environ['AMAP_API_KEY']
    with ASGIServer(('127.0.0.1',args.port),create_research_app()) as server:
        print(f'TraceMate Research: http://127.0.0.1:{server.server_port}',flush=True)
        try:server.serve_forever()
        except KeyboardInterrupt:pass
