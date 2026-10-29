"""Explicit live acceptance tool: refresh walking data and capture the shared AMap renderer.

Run manually from the repository root. Preserves provider attribution and never exports keys.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
from datetime import date
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from web_server import ExclusiveHTTPServer,handler_for
from src.web_app import WebApplication
from src.web_sdk import load_local_environment


def main():
    load_local_environment()
    if not os.environ.get('AMAP_WEB_SERVICE_KEY'):
        os.environ['AMAP_WEB_SERVICE_KEY']=os.environ.get('AMAP_API_KEY','')
    if not os.environ.get('AMAP_WEB_SERVICE_KEY') or not os.environ.get('AMAP_JS_API_KEY'):
        raise RuntimeError('Map credentials must be configured locally')
    app=WebApplication()
    pending=ROOT/'.runtime/curated-walking-capture.json'
    snapshots=json.loads(pending.read_text(encoding='utf-8')) if '--reuse' in sys.argv and pending.exists() else {}
    output=ROOT/'frontend/assets/curated';output.mkdir(parents=True,exist_ok=True)
    for item in app.curated.definitions:
        if item['id'] in snapshots:continue
        route=app.curated.start(item['id']).route_plan.to_dict()
        if route['walking_data_status']!='AVAILABLE':
            raise RuntimeError('Live walking data unavailable: '+item['id'])
        snapshots[item['id']]=dict(poi_ids=[s['poi_id'] for s in route['ordered_pois']],
            coordinates=[list(s['estimated_coordinates']) for s in route['ordered_pois']],
            walking={k:route[k] for k in ('planning_distance_m','planning_duration_min','walking_distance_m','walking_duration_s','walking_legs','route_geometry','walking_data_status','walking')},
            map_image='/assets/curated/'+item['id']+'.png',mapped_on=date.today().isoformat())
        print(item['id'],round(route['walking_distance_m']),round(route['walking_duration_s']/60),flush=True)
        pending.write_text(json.dumps(snapshots,ensure_ascii=False,indent=2),encoding='utf-8')
    app.curated.snapshots=snapshots
    catalogue=app.curated.catalogue
    app.curated.catalogue=lambda:catalogue(include_geometry=True)
    server=ExclusiveHTTPServer(('127.0.0.1',0),handler_for(app))
    threading.Thread(target=server.serve_forever,daemon=True).start()
    code=r'''
const {chromium}=require('playwright');
(async()=>{const browser=await chromium.launch({channel:'msedge',headless:true});try{
 const page=await browser.newPage({viewport:{width:1000,height:720},deviceScaleFactor:1});
 await page.route('**/capture-map',r=>r.fulfill({contentType:'text/html',body:'<!doctype html><link rel="stylesheet" href="/styles.css"><style>body{margin:0}#capture{width:1000px;height:720px;position:relative}.map-controls{display:none}.map-legend{bottom:30px!important}</style><div id="capture"></div>'}));
 const base=process.env.CAPTURE_URL;
 await page.goto(base+'/capture-map');
 const walks=(await(await page.request.get(base+'/api/curated')).json()).walks;
 for(const walk of walks){
  await page.evaluate(async walk=>{
   window.captureMap?.destroy();
   const boot=await(await fetch('/api/bootstrap')).json();
   const {MapController}=await import('/map-controller.js');const {translator}=await import('/i18n.js');
   window.captureMap=new MapController(document.querySelector('#capture'),{stops:walk.route.ordered_pois,legs:walk.route.walking_legs,catalogue:boot.pois,lang:'en',t:translator('en'),live:true,jsKey:boot.capabilities.map_js_key});
  },walk);
  await page.waitForSelector('#capture[data-map-ready=true]',{timeout:30000});
  await page.waitForTimeout(2500);
  await page.locator('#capture').screenshot({path:'frontend'+walk.map_image});
 }
}finally{await browser.close();}})().catch(e=>{console.error(e);process.exit(1)});
'''
    env=dict(os.environ,CAPTURE_URL=f'http://127.0.0.1:{server.server_port}')
    env.setdefault('NODE_PATH',r'C:\Users\huawei\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\node_modules')
    try:
        subprocess.run(['node','-'],input=code,text=True,env=env,cwd=ROOT,check=True,timeout=240)
        (ROOT/'data/curated_walking.json').write_text(json.dumps(snapshots,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    finally:
        server.shutdown();server.server_close()


if __name__=='__main__':main()
