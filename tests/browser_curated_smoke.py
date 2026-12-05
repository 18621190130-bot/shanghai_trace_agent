"""Desktop/mobile responsive integration with the real planner and offline providers."""
import os
import subprocess
import sys
import threading
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
os.environ.update(AMAP_WEB_SERVICE_KEY='',AMAP_API_KEY='',DEEPSEEK_API_KEY='',AMAP_JS_API_KEY='',AMAP_JS_SECURITY_CODE='')
from src.web_app import WebApplication
from src.asgi_server import ASGIServer as ThreadingHTTPServer
from web_server import handler_for
server=ThreadingHTTPServer(('127.0.0.1',0),handler_for(WebApplication()))
thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
code=r'''
const {chromium}=require('playwright');const assert=require('node:assert/strict');
(async()=>{const browser=await chromium.launch({channel:'msedge',headless:true});try{
 for(const width of [1440,1024,440,320]){
  const context=await browser.newContext({viewport:{width,height:1000}}),p=await context.newPage();
  const errors=[];p.on('pageerror',e=>errors.push(e.message));
  const base=process.env.CURATED_URL;
  const collection=async()=>{if(width<761){await p.locator('.site-header [href="#explore"]').click();await p.locator('.explore-switch [href="#curated"]').click();}else await p.locator('.site-header [href="#curated"]').click();await p.waitForSelector('.curated-walk');};
  const navNames=()=>p.locator('.site-header nav a:visible .nav-label-'+(width<761?'mobile':'desktop')).allTextContents();
  const snapshot=async()=>(await(await p.request.get(base+'/api/bootstrap')).json()).trip;
  await p.goto(base+'/#curated');await p.waitForSelector('.curated-walk');
  const rows=(await(await p.request.get(base+'/api/curated')).json()).walks;
  assert.equal(await p.locator('.curated-walk').count(),6);
  assert.equal(await p.locator('.curated-map img').count(),6);
  assert.equal(await p.locator('.curated-cover img').count(),6);
  for(const img of await p.locator('.curated-cover img').all()){await img.scrollIntoViewIfNeeded();await img.evaluate(i=>i.decode());}
  await p.evaluate(()=>scrollTo(0,0));
  assert.deepEqual(await navNames(),width<761?['Explore','Plan','Walk','My']:['Explore the city','Curated walks','Plan a walk','My']);
  assert.equal(await p.locator('.site-header .nav-curated').isVisible(),width>=761);
  assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
  if(width===1440){const a=await p.locator('.curated-editorial').first().boundingBox(),b=await p.locator('.curated-visuals').first().boundingBox();assert.ok(b.x>a.x+a.width);}
  for(const img of await p.locator('.curated-map img').all()){await img.scrollIntoViewIfNeeded();await img.evaluate(i=>i.decode());}
  await p.evaluate(()=>scrollTo(0,0));await p.screenshot({path:`.runtime/curated-${width}-en.png`,fullPage:width===440});
  await p.locator('[data-action=language]').click();assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
  await p.screenshot({path:`.runtime/curated-${width}-zh.png`});await p.locator('[data-action=language]').click();
  const first=rows[0].stops[0].poi_id;
  await p.locator(`[data-action=gallery-poi][data-value=${first}]`).click();await p.waitForSelector('.poi-detail');
  assert.equal((await snapshot()),null);
  await p.locator('.poi-detail [data-action=close-detail]').click();assert.equal(await p.locator('.curated-walk').count(),6);
  for(const row of width===1440?rows:rows.slice(0,1)){
   await p.locator(`[data-action=curated-start][data-value=${row.id}]`).click();await p.waitForSelector('.smart-start');
   assert.equal(new URL(p.url()).hash,'#route');let trip=await snapshot();
   assert.deepEqual(await navNames(),width<761?['Explore','Plan','Walk','My']:['Explore the city','Curated walks','Plan a walk','Your walk','My']);
   assert.deepEqual(trip.active_route.ordered_pois.map(x=>x.poi_id),row.stops.map(x=>x.poi_id));
   assert.equal(trip.status,'PLANNED');assert.deepEqual(trip.visited_poi_ids,[]);
   if(width===1440&&row.id===rows[0].id){
    await p.reload();await p.waitForSelector('.smart-start');
    await p.locator('[data-action=regenerate]').click();await p.waitForSelector('.smart-start');
    trip=await snapshot();assert.equal(trip.curated_walk_id,row.id);
    assert.deepEqual(trip.active_route.ordered_pois.map(x=>x.poi_id),row.stops.map(x=>x.poi_id));
   }
   await collection();
   assert.equal((await snapshot()).trip_id,trip.trip_id);
  }
  await p.locator('.site-header [href="#route"]').click();await p.waitForSelector('.smart-start');
  let trip=await snapshot();await p.request.post(base+'/api/trip/action',{data:{action:'start',revision:trip.state_revision}});
  await p.reload();await p.waitForSelector('.workspace');trip=await snapshot();
  await collection();
  await p.locator('[data-action=curated-start]').first().click();await p.waitForSelector('dialog');
  await p.locator('dialog [data-action=close-modal]').first().click();assert.equal((await snapshot()).trip_id,trip.trip_id);
  await p.locator('[data-action=curated-start]').first().click();await p.locator('[data-action=replace-walk]').click();await p.waitForSelector('.smart-start');
  assert.notEqual((await snapshot()).trip_id,trip.trip_id);
  await p.locator('.site-header [href="#plan"]').click();await p.waitForSelector('#setup-form');
  assert.equal(await p.locator('.mode-option').count(),2);assert.equal(await p.getByText('Surprise me',{exact:true}).count(),0);
  assert.deepEqual(errors,[]);await context.close();
 }
 console.log('PASS curated: six exact routes, four zones, bilingual 1440/1024/440/320, POI details, six map images, two modes, state persistence, confirmed active replacement. Physical-device acceptance remains separate.');
}finally{await browser.close();}})().catch(e=>{console.error(e);process.exit(1)});
'''
env=dict(os.environ,CURATED_URL=f'http://127.0.0.1:{server.server_port}')
env.setdefault('NODE_PATH',r'C:\Users\huawei\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\node_modules')
try:
    result=subprocess.run(['node','-'],input=code,text=True,encoding="utf-8",env=env,timeout=240)
    if result.returncode:raise SystemExit(result.returncode)
finally:server.shutdown();server.server_close();thread.join()
